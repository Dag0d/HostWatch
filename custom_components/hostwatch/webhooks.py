"""Webhook handlers used by paired HostWatch agents."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

from aiohttp import web
from aiohttp.hdrs import METH_POST
from homeassistant.components import webhook
from homeassistant.core import HomeAssistant, callback

from .const import (
    CONF_COMMAND_POLL_WEBHOOK_ID,
    CONF_COMMAND_RESULT_WEBHOOK_ID,
    CONF_HEARTBEAT_WEBHOOK_ID,
    CONF_METRICS_WEBHOOK_ID,
    DOMAIN,
    NODE_WEBHOOKS,
)
from .maintenance import async_notify_command_run_updated
from .runtime import HostWatchConfigEntry, HostWatchRuntime
from .storage import get_storage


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
    runtime.update(patch)
    await get_storage(hass).async_patch_node(runtime.node_id, patch)
    return web.json_response(
        {
            "status": "accepted",
            "received_metrics": list(payload.get("metrics", {}).keys()),
        }
    )


async def _handle_command_result(
    hass: HomeAssistant, runtime: HostWatchRuntime, payload: dict[str, Any]
) -> web.Response:
    run_id = payload.get("run_id")
    if isinstance(run_id, str):
        status = payload.get("status")
        event = payload.get("event")
        if event in ("started", "chunk"):
            status = "running"
        elif event == "finished":
            status = status or "completed"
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
    command = await get_storage(hass).async_pop_next_command(runtime.node_id)
    return web.json_response({"command": command})


async def _handle_webhook(
    secret: str,
    runtime: HostWatchRuntime,
    handler: Callable[[HomeAssistant, HostWatchRuntime, dict[str, Any]], Awaitable[web.Response]],
    hass: HomeAssistant,
    _webhook_id: str,
    request: web.Request,
) -> web.Response:
    payload = await request.json()
    if not isinstance(payload, dict) or payload.get("node_secret") != secret:
        return web.json_response({"error": "unauthorized"}, status=401)
    return await handler(hass, runtime, payload)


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
