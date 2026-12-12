"""Exercise the native update path from legacy to secure agents."""
import hmac
import json

import pytest
from homeassistant.helpers import entity_registry as er
from test_actions import SIGNED_RELEASE
from test_setup import post

from custom_components.hostwatch.const import AGENT_RELEASE_LATEST_URL, DOMAIN
from custom_components.hostwatch.storage import get_storage
from custom_components.hostwatch.transport import seal, transport_key


@pytest.mark.parametrize("target", ["2026.12.4", "2027.1.1", "2027.1.2"])
async def test_migration(hass, add_node, aioclient_mock, target):
    aioclient_mock.clear_requests()
    release = json.loads(json.dumps(SIGNED_RELEASE).replace("2026.12.2", target))
    aioclient_mock.get(AGENT_RELEASE_LATEST_URL, json=release)
    entry = await add_node("test", online=True, agent_version="2026.12.2")
    await hass.services.async_call(DOMAIN, "refresh_agent_updates", {}, blocking=True)
    await hass.async_block_till_done()
    entity = er.async_get(hass).async_get_entity_id("update", DOMAIN, "test_agent")
    await hass.services.async_call("update", "install", {"entity_id": entity}, blocking=True)
    storage = get_storage(hass)
    command = await storage.async_pop_next_command("test")
    assert command["version"] == "2026.12.3"
    node = entry.data
    secret = node["node_secret"]
    await post(hass, node, "command_result_webhook_id", {
        "node_secret": secret, "run_id": command["run_id"], "event": "finished", "status": "completed",
    })
    assert storage.get_command_run("test", command["run_id"])["status"] == "running"
    if target == "2027.1.2":
        route = "command_result_webhook_id"
        reply = await post(hass, node, route, {"v": 2, "challenge": True})
        nonce = json.loads(reply.body)["challenge"]
        body = {"v": 2, "challenge": nonce, "migration_failed": "invalid"}
        assert (await post(hass, node, route, body)).status == 401
        body["migration_failed"] = hmac.digest(secret.encode(), ("migration-failed:" + nonce).encode(), "sha256").hex()
        assert (await post(hass, node, route, body)).status == 200
        assert storage.get_command_run("test", command["run_id"])["status"] == "error"
        assert not entry.runtime_data.secure
        return
    route = "metrics_webhook_id"
    for version in ["2026.12.2", "2026.12.4", "2026.12.4"]:
        reply = await post(hass, node, route, {"v": 2, "challenge": True})
        challenge = json.loads(reply.body)["challenge"]
        request = seal(transport_key(secret, node[route], "request"), challenge, {"agent_version": version})
        reply = await post(hass, node, route, request | {"challenge": challenge})
        assert reply.status == 200
    assert storage.get_command_run("test", command["run_id"])["status"] == "completed"
    if target != "2026.12.4":
        assert (await storage.async_pop_next_command("test"))["version"] == target
    assert await storage.async_pop_next_command("test") is None
