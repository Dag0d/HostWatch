"""Verify storage lifecycle and command retention."""

import pytest

from custom_components.hostwatch.const import (
    DOMAIN,
    MAX_COMMAND_RUNS_PER_COMMAND,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from custom_components.hostwatch.storage import HostWatchStorage, get_storage


async def test_storage_restores_and_sanitizes_legacy_runs(hass, hass_storage):
    duplicate_runs = MAX_COMMAND_RUNS_PER_COMMAND + 2
    runs = {
        str(number): {
            "id": str(number), "command_type": "apt_upgrade",
            "created_at": f"2026-12-01T10:{number:02}:00Z", "output": "old persistent output",
        } for number in range(duplicate_runs)
    }
    hass_storage[STORAGE_KEY] = {
        "version": STORAGE_VERSION,
        "minor_version": 1,
        "key": STORAGE_KEY,
        "data": {"nodes": {"test": {"node_id": "test", "command_runs": runs}}},
    }
    storage = HostWatchStorage(hass)
    await storage.async_load()
    restored = storage.get_recent_command_runs("test")
    assert len(restored) == MAX_COMMAND_RUNS_PER_COMMAND
    assert restored[0]["id"] == str(duplicate_runs - 1)
    assert not any("output" in run for run in restored)
    assert hass_storage[STORAGE_KEY]["data"]["nodes"]["test"]["command_runs"] == {
        run["id"]: run for run in restored
    }


async def test_unknown_node_storage_operations(hass):
    storage = HostWatchStorage(hass)
    assert not storage.is_maintenance_enabled("missing")
    assert storage.get_maintenance_enabled_until("missing") is None
    assert storage.get_recent_command_runs("missing") == []
    assert not await storage.async_enable_maintenance("missing")
    assert await storage.async_create_command_run("missing", "apt_upgrade") is None
    assert await storage.async_pop_next_command("missing") is None
    assert await storage.async_update_command_run("missing", "run") is None
    assert storage.get_command_run("missing", "run") is None
    await storage.async_patch_node("missing", {"online": True})
    await storage.async_update_status("missing", online=True)
    await storage.async_enqueue_command("missing", {"type": "apt_upgrade"})
    assert storage.iter_nodes() == []


@pytest.mark.parametrize(("timestamp", "valid"), [
    ("invalid", False), ("2099-12-01T10:00:00", True), ("2000-12-01T10:00:00Z", False),
])
async def test_maintenance_expiration(hass, add_node, timestamp, valid):
    await add_node(maintenance={"enabled_until": timestamp})
    storage = get_storage(hass)
    assert storage.is_maintenance_enabled("test") is valid
    assert await storage.async_update_command_run("test", "not-a-run") is None
    await hass.services.async_call(
        DOMAIN, "get_apt_summary", {"create_notification": False}, blocking=True
    )
