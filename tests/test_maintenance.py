"""Verify maintenance access control, command validation, and output history."""

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.hostwatch.const import DOMAIN
from custom_components.hostwatch.storage import get_storage

ROOT = "/api/hostwatch/maintenance/test"


async def enable_maintenance(hass):
    registry = er.async_get(hass)
    button = registry.async_get_entity_id("button", DOMAIN, "test_maintenance_mode")
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)


async def test_panel_command_and_output_lifecycle(hass, add_node, hass_client):
    entry = await add_node(
        "test", capabilities={"raspberryPiBootloader": True, "raspberryPi5": True},
        platform={"connectionStyle": "vpn"},
    )
    client = await hass_client()
    url = "/hostwatch/maintenance/test"
    page = await client.get(url)
    assert page.status == 200
    assert "HostWatch Maintenance - test" in await page.text()
    assert (await client.get("/hostwatch/maintenance/missing")).status == 404
    assert (await client.get(f"{ROOT}/../missing/state")).status == 404
    assert (await client.post(f"{ROOT}/command", json={})).status == 403
    assert (await client.post(f"{ROOT}/output/no-run")).status == 403
    state = await (await client.get(f"{ROOT}/state")).json()
    assert not state["maintenance"]["enabled"]
    assert {"set_eeprom_track", "set_eeprom_flashrom", "show_vpn_recovery_history"} <= {
        cmd["type"] for cmd in state["commands"]
    }

    await enable_maintenance(hass)
    for data, error in [
        ({"command_type": "not-allowed"}, "unsupported_command"),
        ({"command_type": "reboot"}, "confirmation_required"),
        ({"command_type": "set_eeprom_track", "confirmation": "set_eeprom_track", "track": "invalid"},
         "invalid_command_parameters"),
    ]:
        response = await client.post(f"{ROOT}/command", json=data)
        assert response.status == 400
        assert (await response.json())["error"] == error

    command = {"command_type": "set_eeprom_track", "confirmation": "set_eeprom_track", "track": "latest"}
    response = await client.post(f"{ROOT}/command", json=command)
    assert response.status == 200
    run = (await response.json())["run"]
    run_id = run["id"]
    assert run["status"] == "queued"
    storage = get_storage(hass)
    assert (await storage.async_pop_next_command("test"))["track"] == "latest"
    assert (await client.post(f"{ROOT}/output/no-run")).status == 404
    assert await (await client.post(f"{ROOT}/output/{run_id}")).json() == {"status": "requested"}
    assert (await storage.async_pop_next_command("test"))["target_run_id"] == run_id
    entry.runtime_data.set_command_output(run_id, "command output")
    assert await (await client.post(f"{ROOT}/output/{run_id}")).json() == {
        "status": "available", "output": "command output",
    }
    state = await (await client.get(f"{ROOT}/state")).json()
    assert state["maintenance"]["enabled"]
    assert state["runs"][0]["output"] == "command output"
    assert "output" not in storage.get_command_run("test", run_id)
    assert (await client.post("/api/hostwatch/maintenance/missing/command", json={})).status == 404
    assert (await client.post("/api/hostwatch/maintenance/missing/output/no-run")).status == 404


async def test_panel_translations_and_admin_auth(hass, add_node, hass_client_no_auth):
    await add_node()
    client = await hass_client_no_auth()
    assert (await client.get(f"{ROOT}/state")).status == 401
    i18n = "/api/hostwatch/maintenance/i18n"
    en = await (await client.get(f"{i18n}/en")).json()
    assert await (await client.get(f"{i18n}/fr")).json() == en
    assert await (await client.get(f"{i18n}/de-DE")).json() != en
    assert (await client.get("/api/hostwatch/maintenance/missing/events")).status == 404
    async with client.ws_connect(f"{ROOT}/events") as ws:
        await ws.send_json({"type": "auth", "access_token": "invalid"})
        await ws.receive()
        assert ws.close_code == 1008


async def test_non_admin_cannot_use_maintenance_api(
    hass, add_node, hass_client, hass_read_only_access_token
):
    await add_node()
    await enable_maintenance(hass)
    client = await hass_client(hass_read_only_access_token)
    assert (await client.get(f"{ROOT}/state")).status == 403
    assert (await client.post(f"{ROOT}/command", json={"command_type": "refresh_apt_check"})).status == 403
    assert (await client.post(f"{ROOT}/output/no-run")).status == 403
    async with client.ws_connect(f"{ROOT}/events") as ws:
        await ws.send_json({"type": "auth", "access_token": hass_read_only_access_token})
        await ws.receive()
        assert ws.close_code == 1008


async def test_panel_websocket_updates(hass, add_node, hass_client, hass_access_token):
    await add_node()
    await enable_maintenance(hass)
    client = await hass_client()
    async with client.ws_connect(f"{ROOT}/events") as ws:
        await ws.send_json({"type": "auth", "access_token": hass_access_token})
        assert await ws.receive_json(timeout=2) == {"type": "runs", "runs": []}
        response = await client.post(f"{ROOT}/command", json={"command_type": "refresh_apt_check"})
        assert response.status == 200
        run = (await response.json())["run"]
        assert (await ws.receive_json(timeout=2))["runs"] == [run]


@pytest.mark.parametrize("payload", ["not-json", "[]", '{"type":"other"}', '{"type":"auth"}', b"binary"])
async def test_panel_websocket_rejects_bad_auth(hass, add_node, hass_client_no_auth, payload):
    await add_node()
    client = await hass_client_no_auth()
    async with client.ws_connect(f"{ROOT}/events") as ws:
        if isinstance(payload, bytes):
            await ws.send_bytes(payload)
        else:
            await ws.send_str(payload)
        await ws.receive()
        assert ws.close_code == 1008


async def test_panel_uses_local_timeout_on_missing_auth(hass, add_node, hass_client_no_auth):
    await add_node()
    client = await hass_client_no_auth()
    real_wait = asyncio.wait_for

    async def quicker_wait(awaitable, timeout):
        return await real_wait(awaitable, 0.01 if timeout == 10 else timeout)

    with patch("custom_components.hostwatch.maintenance.asyncio.wait_for", quicker_wait):
        async with client.ws_connect(f"{ROOT}/events") as ws:
            await ws.receive(timeout=2)
            assert ws.close_code == 1008
