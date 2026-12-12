"""Verify in-app panel registration and server-side maintenance authorization."""

from datetime import UTC, datetime, timedelta

import pytest
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.helpers import entity_registry as er

from custom_components.hostwatch.const import DOMAIN, MAINTENANCE_PANEL_PATH
from custom_components.hostwatch.maintenance import (
    PANEL_MODULE_URL,
    async_notify_command_run_updated,
)
from custom_components.hostwatch.storage import get_storage


async def enable_maintenance(hass, node="test"):
    registry = er.async_get(hass)
    button = registry.async_get_entity_id("button", DOMAIN, f"{node}_maintenance_mode")
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)


async def send(ws, operation, **fields):
    await ws.send_json_auto_id({"type": f"hostwatch/maintenance/{operation}", **fields})
    return await ws.receive_json(timeout=3)


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_custom_panel_registers_without_yaml(hass, add_node, hass_client_no_auth, hass_ws_client):
    await add_node()
    panel = hass.data[DATA_PANELS][MAINTENANCE_PANEL_PATH]
    assert panel.require_admin
    assert panel.sidebar_title is None
    assert panel.sidebar_icon is None
    assert panel.config["_panel_custom"]["embed_iframe"] is False
    assert panel.config["_panel_custom"]["module_url"] == PANEL_MODULE_URL
    routes = {
        route.resource.canonical for route in hass.http.app.router.routes()
        if route.resource is not None and "hostwatch" in route.resource.canonical
    }
    assert routes == {PANEL_MODULE_URL}

    client = await hass_client_no_auth()
    module = await client.get(PANEL_MODULE_URL)
    assert module.status == 200
    source = await module.text()
    assert "hostwatch-maintenance-panel" in source
    for private_auth in ("hassTokens", "localStorage", "/auth/token", "access_token"):
        assert private_auth not in source

    async with client.ws_connect("/api/websocket") as ws:
        assert (await ws.receive_json(timeout=3))["type"] == "auth_required"
        await ws.send_json({"type": "hostwatch/maintenance/state", "id": 1, "node_id": "test"})
        assert (await ws.receive_json(timeout=3))["type"] == "auth_invalid"

    admin = await hass_ws_client()
    await admin.send_json_auto_id({"type": "get_panels"})
    assert MAINTENANCE_PANEL_PATH in (await admin.receive_json(timeout=3))["result"]


async def test_panel_command_and_output_lifecycle(hass, add_node, hass_ws_client):
    entry = await add_node(
        "test", capabilities={"raspberryPiBootloader": True, "raspberryPi5": True},
        platform={"connectionStyle": "vpn"},
    )
    await add_node("other")
    ws = await hass_ws_client()
    listing = await send(ws, "nodes")
    assert listing["result"] == [{"id": "other", "name": "other"}, {"id": "test", "name": "test"}]
    state = (await send(ws, "state", node_id="test"))["result"]
    assert not state["maintenance"]["enabled"]
    assert {"set_eeprom_track", "set_eeprom_flashrom", "show_vpn_recovery_history"} <= {
        cmd["type"] for cmd in state["commands"]
    }
    await enable_maintenance(hass)
    for operation, fields, code in [
        ("command", {"node_id": "other", "command_type": "refresh_apt_check"}, "maintenance_mode_required"),
        ("output", {"node_id": "other", "run_id": "any"}, "maintenance_mode_required"),
        ("state", {"node_id": "missing"}, "not_found"),
        ("command", {"node_id": "test", "command_type": "unsupported"}, "unsupported_command"),
        ("command", {"node_id": "test", "command_type": "reboot"}, "confirmation_required"),
        ("command", {"node_id": "test", "command_type": "set_eeprom_track", "confirmation": "set_eeprom_track",
                     "params": {"track": "invalid"}}, "invalid_command_parameters"),
        ("output", {"node_id": "test", "run_id": "missing"}, "not_found"),
    ]:
        response = await send(ws, operation, **fields)
        assert not response["success"]
        assert response["error"]["code"] == code

    command = await send(
        ws, "command", node_id="test", command_type="set_eeprom_track",
        confirmation="set_eeprom_track", params={"track": "latest"},
    )
    run = command["result"]["run"]
    run_id = run["id"]
    storage = get_storage(hass)
    assert (await storage.async_pop_next_command("test"))["track"] == "latest"
    assert (await send(ws, "output", node_id="test", run_id=run_id))["result"] == {"status": "requested"}
    assert (await storage.async_pop_next_command("test"))["target_run_id"] == run_id
    entry.runtime_data.set_command_output(run_id, "command output")
    assert (await send(ws, "output", node_id="test", run_id=run_id))["result"] == {
        "status": "available", "output": "command output",
    }
    assert (await send(ws, "state", node_id="test"))["result"]["runs"][0]["output"] == "command output"
    assert "output" not in storage.get_command_run("test", run_id)
    refresh = await send(ws, "command", node_id="test", command_type="refresh_apt_check")
    assert refresh["success"]
    assert (await storage.async_pop_next_command("test"))["type"] == "refresh_apt_check"


async def test_non_admin_cannot_read_or_manage_active_node(
    hass, add_node, hass_ws_client, hass_read_only_access_token,
):
    await add_node()
    await enable_maintenance(hass)
    ws = await hass_ws_client(access_token=hass_read_only_access_token)
    for operation, fields in [
        ("nodes", {}),
        ("state", {"node_id": "test"}),
        ("subscribe", {"node_id": "test"}),
        ("command", {"node_id": "test", "command_type": "refresh_apt_check"}),
        ("output", {"node_id": "test", "run_id": "any"}),
        ("translations", {"language": "en"}),
    ]:
        response = await send(ws, operation, **fields)
        assert not response["success"]
        assert response["error"]["code"] == "unauthorized"
    await ws.send_json_auto_id({"type": "get_panels"})
    assert MAINTENANCE_PANEL_PATH not in (await ws.receive_json(timeout=3))["result"]
    assert await get_storage(hass).async_pop_next_command("test") is None


async def test_live_subscription_only_invalidates_and_expiry_blocks_output(hass, add_node, hass_ws_client):
    entry = await add_node()
    await enable_maintenance(hass)
    ws = await hass_ws_client()
    subscription = await send(ws, "subscribe", node_id="test")
    assert subscription["success"]
    storage = get_storage(hass)
    run = await storage.async_create_command_run("test", "refresh_apt_check")
    entry.runtime_data.set_command_output(run["id"], "terminal output")
    async_notify_command_run_updated(hass, "test")
    assert (await ws.receive_json(timeout=3))["event"] == {}

    past = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    await storage.async_patch_node("test", {"maintenance": {"enabled_until": past}})
    async_notify_command_run_updated(hass, "test")
    assert (await ws.receive_json(timeout=3))["event"] == {}
    state = (await send(ws, "state", node_id="test"))["result"]
    assert not state["maintenance"]["enabled"]
    assert "output" not in state["runs"][0]
    for operation, fields in [
        ("command", {"command_type": "refresh_apt_check"}),
        ("output", {"run_id": run["id"]}),
    ]:
        response = await send(ws, operation, node_id="test", **fields)
        assert response["error"]["code"] == "maintenance_mode_required"


async def test_panel_translations_ignore_unsupported_language(hass, add_node, hass_ws_client):
    await add_node()
    ws = await hass_ws_client()
    en = (await send(ws, "translations", language="en"))["result"]
    assert (await send(ws, "translations", language="../private"))["result"] == en
    assert (await send(ws, "translations", language="fr"))["result"] == en
    assert (await send(ws, "translations", language="de-DE"))["result"] != en
