"""Verify offline startup, webhook routing, and the config entry lifecycle."""

import json
from http import HTTPStatus

import pytest
from homeassistant.components.webhook import async_handle_webhook
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util.aiohttp import MockRequest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hostwatch.const import DOMAIN, NODE_WEBHOOKS
from custom_components.hostwatch.storage import get_storage


def make_node(name="test"):
    return {
        "node_id": name,
        "node_name": name,
        "node_secret": f"{name}-secret",
        "online": False,
        **{key: f"{name}-{key}" for key in NODE_WEBHOOKS},
    }


async def post(hass, node, key, payload):
    return await async_handle_webhook(
        hass, node[key], MockRequest(json.dumps(payload).encode(), "test", method="POST")
    )


@pytest.mark.parametrize("damage", ["missing", "secret", "webhook", "duplicate_webhook"])
async def test_invalid_pairing_fails_setup(hass, damage):
    assert await async_setup_component(hass, DOMAIN, {})
    node = make_node()
    if damage == "duplicate_webhook":
        node["heartbeat_webhook_id"] = node["metrics_webhook_id"]
    entry = MockConfigEntry(domain=DOMAIN, data=node)
    entry.add_to_hass(hass)
    if damage != "missing":
        await get_storage(hass).async_upsert_node(dict(node))
    if damage in ("secret", "webhook"):
        key = "node_secret" if damage == "secret" else "heartbeat_webhook_id"
        await get_storage(hass).async_patch_node(node["node_id"], {key: "different"})
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    await hass.async_block_till_done()
    assert entry.async_get_active_flows(hass, {"reauth"})


async def test_offline_startup_webhooks_and_reload(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    assert hass.services.has_service(DOMAIN, "get_apt_summary")
    storage = get_storage(hass)
    node = make_node()
    other = make_node("other")
    entries = []
    for data in (node, other):
        await storage.async_upsert_node(dict(data))
        entry = MockConfigEntry(domain=DOMAIN, data=data)
        entry.add_to_hass(hass)
        entries.append(entry)

    registry = er.async_get(hass)
    legacy = registry.async_get_or_create(
        "sensor", DOMAIN, "test_uptime_seconds", config_entry=entries[0],
        suggested_object_id="custom_renamed_uptime",
    )

    for entry in entries:
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entries[0].state is ConfigEntryState.LOADED
    assert registry.async_get(legacy.entity_id) is None

    online = registry.async_get_entity_id("binary_sensor", DOMAIN, "test_online")
    other_online = registry.async_get_entity_id("binary_sensor", DOMAIN, "other_online")
    assert hass.states.get(online).state == STATE_OFF
    assert hass.states.get(other_online).state == STATE_OFF

    response = await post(hass, node, "heartbeat_webhook_id", {"node_secret": other["node_secret"]})
    assert response.status == HTTPStatus.UNAUTHORIZED
    assert hass.states.get(online).state == STATE_OFF

    payload = {"node_secret": node["node_secret"]}
    response = await post(hass, node, "metrics_webhook_id", payload | {
        "metrics": {"cpu": {"usage_percent": 23.45}, "boot_time": "2026-12-01T10:00:00Z"},
    })
    assert response.status == HTTPStatus.OK
    await hass.async_block_till_done()
    assert hass.states.get(online).state == STATE_ON
    assert hass.states.get(other_online).state == STATE_OFF
    cpu = registry.async_get_entity_id("sensor", DOMAIN, "test_cpu_usage_percent")
    assert hass.states.get(cpu).state == "23"
    assert registry.async_get_entity_id("sensor", DOMAIN, "test_boot_time") is not None

    run = await storage.async_create_command_run("test", "apt_upgrade", maintenance=False)
    response = await post(hass, node, "command_poll_webhook_id", payload)
    assert json.loads(response.body)["command"]["run_id"] == run["id"]
    response = await post(hass, node, "command_result_webhook_id", payload | {
        "run_id": run["id"], "event": "finished", "output": "completed",
    })
    assert response.status == HTTPStatus.OK
    assert storage.get_command_run("test", run["id"])["status"] == "completed"
    assert entries[0].runtime_data.get_command_output(run["id"]) == "completed"

    runtime = entries[0].runtime_data
    assert await hass.config_entries.async_unload(entries[0].entry_id)
    assert hass.states.get(cpu).state == "unavailable"
    response = await post(hass, node, "heartbeat_webhook_id", payload)
    assert response.body is None
    assert await hass.config_entries.async_setup(entries[0].entry_id)
    await hass.async_block_till_done()
    assert entries[0].runtime_data is not runtime
    response = await post(hass, node, "heartbeat_webhook_id", payload)
    assert json.loads(response.body) == {"status": "ok"}
    assert hass.states.get(cpu).state == "23"
