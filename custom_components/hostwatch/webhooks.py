"""Webhook handlers used by paired HostWatch agents."""

from __future__ import annotations

import hmac
import json
import secrets
from time import monotonic
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

from aiohttp import web
from cryptography.exceptions import InvalidTag
from aiohttp.hdrs import METH_POST
from homeassistant.components import webhook
from homeassistant.core import HomeAssistant, callback

from .const import (
    CONF_COMMAND_POLL_WEBHOOK_ID,
    CONF_COMMAND_RESULT_WEBHOOK_ID,
    CONF_HEARTBEAT_WEBHOOK_ID,
    CONF_METRICS_WEBHOOK_ID,
    DOMAIN,
    FIRST_SECURE_AGENT,
    NODE_WEBHOOKS,
)
from .maintenance import async_notify_command_run_updated
from .release import compare_versions
from .runtime import HostWatchConfigEntry, HostWatchRuntime
from .storage import get_storage
from .transport import seal, transport_key, unseal


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


async def _async_record_contact(hass: HomeAssistant, runtime: HostWatchRuntime) -> None:
    now = _iso_now()
    runtime.update({"online": True, "last_seen": now})
    await get_storage(hass).async_update_status(runtime.node_id, online=True, last_seen=now)


async def _handle_heartbeat(
    hass: HomeAssistant, runtime: HostWatchRuntime, payload: dict[str, Any]
) -> web.Response:
    await _async_record_contact(hass, runtime)
    return web.json_response({"status": "ok"})


async def _handle_metrics(
    hass: HomeAssistant, runtime: HostWatchRuntime, payload: dict[str, Any]
) -> web.Response:
    now = _iso_now()
    patch = {
        "online": True,
        "last_seen": now,
        "metrics": payload.get("metrics", {}),
        "platform": payload.get("platform", {}),
        "agent_version": payload.get("agent_version"),
    }
    # Do not deep-merge an old deferred count into a legacy agent's new total.
    metrics = patch["metrics"]
    updates = metrics.get("updates") if isinstance(metrics, dict) else None
    apt = updates.get("apt") if isinstance(updates, dict) else None
    if isinstance(apt, dict) and "upgradable_count" in apt:
        apt.setdefault("not_upgraded_count", None)
    if runtime.secure and isinstance(patch["agent_version"], str):
        await _finish_migration(hass, runtime.node_id, patch["agent_version"])
    runtime.update(patch)
    await get_storage(hass).async_patch_node(runtime.node_id, patch)
    return web.json_response(
        {
            "status": "accepted",
            "received_metrics": list(payload.get("metrics", {}).keys()),
        }
    )


async def _finish_migration(hass: HomeAssistant, node_id: str, installed: str) -> None:
    """Only a secure metrics report can complete a bridge installation."""
    storage = get_storage(hass)
    for run in storage.get_recent_command_runs(node_id):
        target = run.get("migration_target")
        if not target or run["status"] != "running":
            continue
        if compare_versions(installed, FIRST_SECURE_AGENT) < 0:
            return
        await storage.async_update_command_run(node_id, run["id"], status="completed", finished=True)
        age = datetime.now(UTC) - datetime.fromisoformat(run["created_at"])
        if timedelta(0) <= age < timedelta(hours=1) and compare_versions(installed, target) < 0:
            await storage.async_create_command_run(
                node_id, "agent_update", params={"version": target}, maintenance=False
            )
        async_notify_command_run_updated(hass, node_id)
        return


async def _handle_command_result(
    hass: HomeAssistant, runtime: HostWatchRuntime, payload: dict[str, Any]
) -> web.Response:
    run_id = payload.get("run_id")
    if isinstance(run_id, str):
        run = get_storage(hass).get_command_run(runtime.node_id, run_id)
        if not run:
            return web.json_response({"status": "ignored"})
        status = payload.get("status")
        event = payload.get("event")
        if event in ("started", "chunk"):
            status = "running"
        elif event == "finished":
            status = status or "completed"
            if run.get("migration_target") and status == "completed":
                event, status = "chunk", "running"
        output = payload.get("output")
        if not isinstance(output, str):
            output = payload.get("message")
        if isinstance(output, str):
            if event == "output_snapshot":
                runtime.set_command_output(run_id, output)
            else:
                runtime.append_command_output(run_id, output)
        if event != "output_snapshot":
            await get_storage(hass).async_update_command_run(
                runtime.node_id,
                run_id,
                status=status if isinstance(status, str) else None,
                returncode=payload.get("returncode") if isinstance(payload.get("returncode"), int) else None,
                finished=event == "finished",
            )
        async_notify_command_run_updated(hass, runtime.node_id)
    await _async_record_contact(hass, runtime)
    return web.json_response({"status": "accepted"})


async def _handle_command_poll(
    hass: HomeAssistant, runtime: HostWatchRuntime, payload: dict[str, Any]
) -> web.Response:
    command = await get_storage(hass).async_pop_next_command(
        runtime.node_id, require_ack=runtime.secure
    )
    return web.json_response({"command": command})


async def _handle_webhook(
    secret: str,
    runtime: HostWatchRuntime,
    handler: Callable[[HomeAssistant, HostWatchRuntime, dict[str, Any]], Awaitable[web.Response]],
    hass: HomeAssistant,
    _webhook_id: str,
    request: web.Request,
) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError
        if payload.get("v") != 2:
            if runtime.secure or payload.get("node_secret") != secret:
                raise ValueError
            return await handler(hass, runtime, payload)
        challenge = payload.get("challenge")
        if challenge is True:
            token = secrets.token_hex(32)
            if len(runtime.challenges) >= 64:
                runtime.challenges.pop(next(iter(runtime.challenges)))
            runtime.challenges[token] = (_webhook_id, monotonic() + 60)
            return web.json_response({"challenge": token})
        if not isinstance(challenge, str) or challenge not in runtime.challenges:
            raise ValueError
        endpoint, deadline = runtime.challenges[challenge]
        if endpoint != _webhook_id or deadline <= monotonic():
            raise ValueError
        if handler is _handle_command_result and "migration_failed" in payload and not runtime.secure:
            proof = hmac.digest(secret.encode(), ("migration-failed:" + challenge).encode(), "sha256").hex()
            if not secrets.compare_digest(proof, str(payload["migration_failed"])):
                raise ValueError
            del runtime.challenges[challenge]
            storage = get_storage(hass)
            for run in storage.get_recent_command_runs(runtime.node_id):
                if run.get("migration_target") and run["status"] == "running":
                    await storage.async_update_command_run(
                        runtime.node_id, run["id"], status="error", finished=True, returncode=1
                    )
                    async_notify_command_run_updated(hass, runtime.node_id)
                    break
            return web.json_response({"status": "accepted"})
        data = unseal(transport_key(secret, endpoint, "request"), challenge, payload)
        del runtime.challenges[challenge]
    except (ValueError, InvalidTag, RecursionError):
        return web.json_response({"error": "unauthorized"}, status=401)
    storage = get_storage(hass)
    if not runtime.secure:
        runtime.secure = True
        await storage.async_patch_node(runtime.node_id, {"secure_transport": True})
    if handler is _handle_command_result and data.get("event") == "received":
        await storage.async_ack_command(runtime.node_id, data.get("command_id"))
        result = {"status": "accepted"}
    else:
        response = await handler(hass, runtime, data)
        result = json.loads(response.body)
    return web.json_response(seal(
        transport_key(secret, endpoint, "response"), payload["box"][:16], result
    ))


@callback
def async_register_node_webhooks(
    hass: HomeAssistant, entry: HostWatchConfigEntry, node: dict[str, Any]
) -> None:
    """Register webhook handlers for a node."""
    for key, handler in (
        (CONF_HEARTBEAT_WEBHOOK_ID, _handle_heartbeat),
        (CONF_METRICS_WEBHOOK_ID, _handle_metrics),
        (CONF_COMMAND_RESULT_WEBHOOK_ID, _handle_command_result),
        (CONF_COMMAND_POLL_WEBHOOK_ID, _handle_command_poll),
    ):
        webhook_id = node[key]
        webhook.async_register(
            hass,
            DOMAIN,
            f"HostWatch {NODE_WEBHOOKS[key]} {node['node_id']}",
            webhook_id,
            partial(_handle_webhook, node["node_secret"], entry.runtime_data, handler),
            allowed_methods=(METH_POST,),
        )
        entry.async_on_unload(partial(webhook.async_unregister, hass, webhook_id))
