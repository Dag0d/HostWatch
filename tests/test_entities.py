"""Verify push entities and connectivity through Home Assistant."""

import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from helpers import get_device
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from test_setup import post

from custom_components.hostwatch.const import DOMAIN
from custom_components.hostwatch.storage import get_storage


async def test_apt_counts(hass, add_node):
    entry = await add_node("test")
    node = entry.data
    for ready, pending in [(17, 10), (17, 9), (0, 9), (0, None)]:
        apt = {"upgradable_count": ready}
        if pending is not None:
            apt["not_upgraded_count"] = pending
        payload = {"node_secret": node["node_secret"], "metrics": {"updates": {"apt": apt}}}
        assert (await post(hass, node, "metrics_webhook_id", payload)).status == 200
        await hass.async_block_till_done()
        registry = er.async_get(hass)
        sensor = hass.states.get(registry.async_get_entity_id("sensor", DOMAIN, "test_apt_upgradable_count"))
        assert sensor.state == str(ready)
        binary = registry.async_get_entity_id("binary_sensor", DOMAIN, "test_apt_updates_available")
        assert hass.states.get(binary).state == (STATE_ON if ready else STATE_OFF)
        if pending is None:
            assert "total_available" not in sensor.attributes
        else:
            assert sensor.attributes["upgradable"] == ready
            assert sensor.attributes["not_upgraded"] == pending
            assert sensor.attributes["total_available"] == ready + pending


async def test_offline_transition_logs_and_restores_unchanged_values(hass, add_node, caplog):
    entry = await add_node(
        "test",
        platform={"connectionStyle": "vpn", "raspberry_model": "Raspberry Pi 5"},
    )
    registry = er.async_get(hass)
    node = entry.data
    caplog.set_level(logging.INFO, logger="custom_components.hostwatch.runtime")
    hass.config.internal_url = "http://192.0.2.20:8123"
    payload = {
        "node_secret": node["node_secret"],
        "platform": {"ipAddresses": [
            {"interface": "eth0", "address": "192.0.2.30"},
            {"interface": "eth0", "address": "192.0.2.31"},
            {"interface": "empty"},
            "malformed",
        ]},
        "metrics": {
            "cpu": {"usage_percent": 23.45, "load_5m": 0.876},
            "memory": {"total_bytes": 4_032_000_000},
            "temperature": {"cpu_celsius": 51.27},
            "boot_time": "2026-12-01T10:00:00",
            "bootloader": {"pending_count": "unknown"},
            "updates": {"apt": {"upgradable_count": 1, "checked_at": "bad date"}},
            "vpn_recovery": {"reconnects_today": 2},
        },
    }

    def state(platform, key):
        return hass.states.get(registry.async_get_entity_id(platform, DOMAIN, f"test_{key}")).state

    assert state("binary_sensor", "online") == STATE_OFF
    assert (await post(hass, node, "metrics_webhook_id", payload)).status == 200
    await hass.async_block_till_done()
    assert state("sensor", "cpu_usage_percent") == "23"
    assert state("sensor", "cpu_load_5m") == "0.9"
    assert state("sensor", "memory_total_bytes") == "4.03"
    assert state("sensor", "cpu_temperature_c") == "51.5"
    assert state("sensor", "boot_time") == "2026-12-01T10:00:00+00:00"
    assert state("sensor", "apt_last_checked") == STATE_UNKNOWN
    assert state("sensor", "vpn_last_reconnect") == STATE_UNKNOWN
    assert state("sensor", "ip_address_eth0") == "192.0.2.30"
    assert state("binary_sensor", "apt_updates_available") == STATE_ON
    assert state("binary_sensor", "bootloader_update_available") == STATE_UNKNOWN
    assert state("binary_sensor", "online") == STATE_ON
    assert "Restored contact" not in caplog.text

    later = datetime.now(UTC) + timedelta(minutes=5)
    with patch("homeassistant.helpers.event.dt_util.utcnow", return_value=later):
        async_fire_time_changed(hass, later)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert state("sensor", "cpu_usage_percent") == STATE_UNAVAILABLE
    assert state("sensor", "vpn_last_reconnect") == STATE_UNAVAILABLE
    assert state("sensor", "ip_address_eth0") == STATE_UNAVAILABLE
    assert state("binary_sensor", "apt_updates_available") == STATE_UNAVAILABLE
    assert state("update", "agent") == STATE_UNAVAILABLE
    assert state("update", "apt_packages") == STATE_UNAVAILABLE
    assert state("binary_sensor", "online") == STATE_OFF
    assert caplog.text.count("Lost contact with HostWatch node test") == 1

    heartbeat = {"node_secret": node["node_secret"]}
    for _ in range(2):
        assert (await post(hass, node, "heartbeat_webhook_id", heartbeat)).status == 200
    await hass.async_block_till_done()
    assert state("binary_sensor", "online") == STATE_ON
    assert state("sensor", "cpu_usage_percent") == "23"
    assert state("sensor", "vpn_last_reconnect") == STATE_UNKNOWN
    assert state("sensor", "ip_address_eth0") == "192.0.2.30"
    assert caplog.text.count("Restored contact with HostWatch node test") == 1

    updated = {"platform": {"connectionStyle": "local", "ipAddresses": ["malformed"]},
               "metrics": {"updates": {"apt": {"upgradable_count": None}}}}
    entry.runtime_data.update(updated)
    await hass.async_block_till_done()
    assert state("sensor", "ip_address_eth0") == STATE_UNKNOWN
    assert state("binary_sensor", "apt_updates_available") == STATE_UNKNOWN
    device = get_device(hass, entry, "test")
    assert device.model == "Raspberry Pi"


async def test_command_output_chunk_and_snapshot(hass, add_node):
    entry = await add_node(platform={"cpuModel": "Test CPU", "cpuCores": 4})
    storage = get_storage(hass)
    run = await storage.async_create_command_run("test", "apt_upgrade", maintenance=False)
    payload = {"node_secret": entry.data["node_secret"], "run_id": run["id"]}
    for event, body in (
        ("started", {"message": "started\n"}),
        ("chunk", {"output": "chunk\n"}),
        ("output_snapshot", {"output": "replacement\n"}),
        ("finished", {"returncode": 0}),
    ):
        reply = await post(hass, entry.data, "command_result_webhook_id", payload | body | {"event": event})
        assert reply.status == 200
    assert entry.runtime_data.get_command_output(run["id"]) == "replacement\n"
    assert storage.get_command_run("test", run["id"])["returncode"] == 0
    device = get_device(hass, entry, "test")
    assert device.hw_version == "Test CPU (4 cores)"


async def test_stale_scan_keeps_recent_nodes_online(hass, add_node):
    recent = "2099-12-01T10:00:00"
    await add_node("recent", online=True, last_seen=recent)
    await add_node("missing_timestamp", online=True)
    await add_node("invalid_timestamp", online=True, last_seen="invalid")
    later = datetime.now(UTC) + timedelta(minutes=5)
    with patch("homeassistant.helpers.event.dt_util.utcnow", return_value=later):
        async_fire_time_changed(hass, later)
        await hass.async_block_till_done(wait_background_tasks=True)
    storage = get_storage(hass)
    assert storage.get_node("recent")["online"]
    assert not storage.get_node("missing_timestamp")["online"]
    assert not storage.get_node("invalid_timestamp")["online"]


async def test_device_maintenance_link_is_internal(hass, add_node):
    hass.config.external_url = "https://ha.example.invalid"
    entry = await add_node("test")
    device = get_device(hass, entry, "test")
    assert device.configuration_url == "homeassistant://hostwatch-maintenance/test"

    dr.async_get(hass).async_update_device(
        device.id, configuration_url="https://ha.example.invalid/standalone-panel"
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert get_device(hass, entry, "test").configuration_url == "homeassistant://hostwatch-maintenance/test"
