"""Verify the HA update entities and the snapshots they publish."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_platform
from homeassistant.helpers import entity_registry as er
from test_actions import SIGNED_RELEASE
from test_setup import post

from custom_components.hostwatch.const import AGENT_RELEASE_LATEST_URL, DOMAIN
from custom_components.hostwatch.maintenance import async_notify_command_run_updated
from custom_components.hostwatch.release import compare_versions
from custom_components.hostwatch.storage import get_storage
from custom_components.hostwatch.update import (
    _apt_latest_marker,
    _compare_markers,
    _format_marker,
    _marker_epoch,
    _parse_run_timestamp,
    summarize_release_notes,
)


async def test_update_installation_progress_and_release_notes(
    hass, add_node, aioclient_mock, hass_ws_client
):
    aioclient_mock.clear_requests()
    aioclient_mock.get(AGENT_RELEASE_LATEST_URL, json=SIGNED_RELEASE)
    entry = await add_node("test", online=True, agent_version="2026.12.0")
    await hass.services.async_call(DOMAIN, "refresh_agent_updates", {}, blocking=True)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    agent_id = registry.async_get_entity_id("update", DOMAIN, "test_agent")
    apt_id = registry.async_get_entity_id("update", DOMAIN, "test_apt_packages")
    assert hass.states.get(agent_id).state == STATE_ON
    assert hass.states.get(agent_id).attributes["release_url"] == SIGNED_RELEASE["html_url"]
    await post(hass, entry.data, "metrics_webhook_id", {
        "node_secret": entry.data["node_secret"],
        "agent_version": "2026.12.0",
        "metrics": {"updates": {
            "apt": {"supported": True, "last_upgraded_at": "2026-11-27T09:00:00Z"},
            "apt_update": {
                "updates_available": True, "checked_at": "2026-12-01T10:00:00Z",
                "upgradable_count": 3,
                "preview": "Calculating upgrade...  \n\n\nThe following packages will be upgraded:\n"
                           "  docker-ce  \nNeed to get 12 MB of archives.\n",
            },
        }},
    })
    await hass.async_block_till_done()
    assert hass.states.get(apt_id).state == STATE_ON
    assert "3 package(s) pending upgrade" in hass.states.get(apt_id).attributes["release_summary"]
    ws = await hass_ws_client()
    for entity_id, expected in (
        (agent_id, "Release notes"),
        (apt_id, "```text\nCalculating upgrade...\n\nThe following packages will be upgraded:\n"
                 "  docker-ce\n\nNeed to get 12 MB of archives.\n```"),
    ):
        await ws.send_json_auto_id({"type": "update/release_notes", "entity_id": entity_id})
        result = await ws.receive_json()
        assert result["success"]
        assert result["result"] == expected

    storage = get_storage(hass)
    for entity_id, command in ((agent_id, "agent_update"), (apt_id, "apt_upgrade")):
        await hass.services.async_call(
            "update", "install", {"entity_id": entity_id}, blocking=True
        )
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).attributes["in_progress"] is True
        payload = {"node_secret": entry.data["node_secret"]}
        reply = await post(hass, entry.data, "command_poll_webhook_id", payload)
        run = json.loads(reply.body)["command"]
        assert run["type"] == command
        if command == "agent_update":
            assert run["version"] == "2026.12.2"
        await post(hass, entry.data, "command_result_webhook_id", payload | {
            "run_id": run["run_id"], "event": "started",
        })
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).attributes["in_progress"] is True
        await post(hass, entry.data, "command_result_webhook_id", payload | {
            "run_id": run["run_id"], "event": "finished", "returncode": 0,
        })
        await hass.async_block_till_done()
        assert storage.get_command_run("test", run["run_id"])["status"] == "completed"
        assert hass.states.get(entity_id).attributes["in_progress"] is False

    entry.runtime_data.update({
        "agent_version": "2026.12.2",
        "metrics": {"updates": {"apt": {"last_upgraded_at": "2026-12-02T10:00:00Z"}}},
    })
    await hass.async_block_till_done()
    assert hass.states.get(agent_id).state == STATE_OFF
    assert hass.states.get(apt_id).state == STATE_OFF
    for entity_id in (agent_id, apt_id):
        state = hass.states.get(entity_id)
        assert state.attributes["installed_version"] == state.attributes["latest_version"]


async def test_polled_or_stale_apt_run_does_not_block_install(hass, add_node):
    await add_node("test", online=True)
    storage = get_storage(hass)
    entity_id = er.async_get(hass).async_get_entity_id("update", DOMAIN, "test_apt_packages")
    run = await storage.async_create_command_run("test", "apt_upgrade", maintenance=False)
    await storage.async_pop_next_command("test")
    async_notify_command_run_updated(hass, "test")
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).attributes["in_progress"] is False
    data = storage.get_node("test")
    stored = data["command_runs"][run["id"]]
    stored["status"] = "running"
    stored["updated_at"] = (datetime.now(UTC) - timedelta(days=1)).replace(tzinfo=None).isoformat()
    await storage.async_upsert_node(data)
    async_notify_command_run_updated(hass, "test")
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).attributes["in_progress"] is False


@pytest.mark.parametrize(("left", "right", "expected"), [
    ("v2026.12.9", "2026.12.10", -1),
    ("1.0", "1.0.0", 0),
    (None, "1.0", -1),
    ("beta", "alpha", 1),
])
def test_compare_release_versions(left, right, expected):
    assert compare_versions(left, right) == expected


@pytest.mark.parametrize(("text", "summary"), [
    ("    \n\n", None),
    ("One\n\n   Two ", "One Two"),
    ("x" * 256, "x" * 252 + "..."),
])
def test_release_summary_limit(text, summary):
    assert summarize_release_notes(text) == summary


@pytest.mark.parametrize(("apt", "snapshot", "expected"), [
    ({}, {"checked_at": "snapshot"}, "snapshot"),
    ({"checked_at": "apt"}, {}, "apt"),
    ({}, {}, None),
    ({}, {"updates_available": True}, None),
])
def test_apt_snapshot_fallback(apt, snapshot, expected):
    assert _apt_latest_marker(apt, snapshot, None) == expected


def test_timestamp_fallbacks():
    assert _compare_markers(None, "2026-12-01") == -1
    assert _format_marker("invalid") == "invalid"
    assert _marker_epoch("invalid") == 0
    assert _parse_run_timestamp("invalid") is None
    assert _parse_run_timestamp(None) is None


async def test_invalid_installs_and_missing_preview(hass, add_node):
    entry = await add_node("test", online=True, metrics={"updates": {
        "apt": {"last_upgraded_at": "2026-12-01T10:00:00Z"},
        "apt_update": {"updates_available": True, "checked_at": "2026-12-02T10:00:00Z"},
    }})
    registry = er.async_get(hass)
    platform = next(p for p in entity_platform.async_get_platforms(hass, DOMAIN) if p.domain == "update")
    agent = platform.entities[registry.async_get_entity_id("update", DOMAIN, "test_agent")]
    apt = platform.entities[registry.async_get_entity_id("update", DOMAIN, "test_apt_packages")]
    assert await agent.async_release_notes() is None
    assert await apt.async_release_notes() is None
    with pytest.raises(ServiceValidationError) as err:
        await agent.async_install(None, False)
    assert err.value.translation_key == "update_not_available"
    await get_storage(hass).async_delete_node("test")
    with pytest.raises(ServiceValidationError) as err:
        await apt.async_install(None, False)
    assert err.value.translation_key == "no_matching_hostwatch_nodes"
    assert not apt.in_progress
    entry.runtime_data.update({"metrics": {"updates": {"apt_update": {"updates_available": False}}}})
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError) as err:
        await apt.async_install(None, False)
    assert err.value.translation_key == "update_not_available"
