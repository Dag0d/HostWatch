"""Verify HostWatch actions, notifications, and release refresh through HA."""

import logging
from unittest.mock import patch

import pytest
from aiohttp import ClientConnectionError
from helpers import get_device
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from custom_components.hostwatch import notifications
from custom_components.hostwatch.const import (
    AGENT_RELEASE_LATEST_URL,
    AGENT_RELEASE_MANIFEST_PREFIX,
    AGENT_RELEASE_TARBALL_PREFIX,
    DOMAIN,
)
from custom_components.hostwatch.release import get_release_manager
from custom_components.hostwatch.storage import get_storage

SIGNED_RELEASE = {
    "tag_name": "v2026.12.2",
    "body": "Release notes",
    "html_url": "https://example.com/release",
    "assets": [
        {"name": f"{AGENT_RELEASE_MANIFEST_PREFIX}2026.12.2.json"},
        {"name": f"{AGENT_RELEASE_MANIFEST_PREFIX}2026.12.2.sig"},
        {"name": f"{AGENT_RELEASE_TARBALL_PREFIX}2026.12.2.tar.gz"},
        {"name": None},
    ],
}


async def call(hass, service, *, response=True, **data):
    return await hass.services.async_call(
        DOMAIN, service, data, blocking=True, return_response=response
    )


async def test_summaries_localized_notification_and_english_response(hass, add_node):
    checked = "2026-12-01T10:00:00Z"
    with patch.object(
        dt_util, "DEFAULT_TIME_ZONE", dt_util.get_time_zone("Europe/Berlin")
    ):
        await add_node("Zeta")
        await add_node("beta", metrics={
            "updates": {"apt": {"upgradable_count": 0, "checked_at": "old"}},
            "bootloader": {"supported": True, "pending_count": 0, "status": "reboot_required"},
        })
        await add_node("Alpha", metrics={
            "updates": {"apt": {"upgradable_count": 3, "checked_at": checked}},
            "bootloader": {"supported": True, "pending_count": 2, "checked_at": checked},
        })
        await add_node("gamma", metrics={"bootloader": {"supported": True, "pending_count": 0}})
        await add_node("delta", metrics={"bootloader": {"supported": True}})
        await hass.config.async_update(language="de")
        with patch("homeassistant.components.persistent_notification.async_create") as notify:
            apt = await call(hass, "get_apt_summary", include_raw=True)
            assert [node["node_name"] for node in apt["nodes"]] == ["Alpha", "beta", "delta", "gamma", "Zeta"]
            assert apt["total_updates"] == 3
            assert apt["nodes_unknown"] == 3
            assert apt["nodes_up_to_date"] == 1
            assert apt["nodes"][0]["last_check"] == "2026-12-01T11:00:00+01:00"
            assert "**Updates**" in apt["raw"]
            assert "**Last check**" in apt["raw"]
            assert notify.call_args.kwargs["notification_id"] == "hostwatch_apt_summary"
            assert "**Letzte Prüfung**" in notify.call_args.args[1]

            boot = await call(hass, "get_bootloader_summary", include_raw=True)
            assert boot["nodes_unknown"] == 2
            assert boot["nodes_up_to_date"] == 1
            assert boot["unsupported_nodes"] == 1
            assert boot["total_pending_updates"] == 2
            assert "No release notes available." in boot["raw"]
            assert notify.call_args.kwargs["notification_id"] == "hostwatch_bootloader_summary"
            assert "### beta" not in notify.call_args.args[1]
            assert await call(hass, "get_apt_summary", response=False, create_notification=False) is None
            assert notify.call_count == 2


async def test_summary_targets_and_apt_queue(hass, add_node):
    supported = await add_node("supported", capabilities={"apt": True})
    unsupported = await add_node("unsupported", capabilities={"apt": False})
    registry = dr.async_get(hass)
    target = get_device(hass, supported, "supported")
    other = get_device(hass, unsupported, "unsupported")
    unrelated = registry.async_get_or_create(
        config_entry_id=supported.entry_id, identifiers={("other", "some_device")}
    )
    for bad, reason in [
        ("invalid", "unknown_device_id"),
        (unrelated.id, "device_not_hostwatch"),
    ]:
        with pytest.raises(ServiceValidationError) as err:
            await call(hass, "get_apt_summary", device_id=bad, create_notification=False)
        assert err.value.translation_key == reason
    selected = await call(
        hass, "get_apt_summary", device_id=[target.id], create_notification=False
    )
    assert [node["node_name"] for node in selected["nodes"]] == ["supported"]
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "prepare_apt_updates", device_id=other.id)
    assert err.value.translation_key == "no_apt_targets"
    result = await call(hass, "prepare_apt_updates")
    assert result["node_count"] == 1
    command = await get_storage(hass).async_pop_next_command("supported")
    assert command["type"] == "prepare_apt_update"
    assert command["run_id"] == result["nodes"][0]["run_id"]
    assert await get_storage(hass).async_pop_next_command("unsupported") is None
    await hass.config_entries.async_remove(unsupported.entry_id)
    assert get_storage(hass).get_node("unsupported") is None


async def test_release_refresh_reports_failures_keeps_cache_and_recovers(
    hass, add_node, aioclient_mock, caplog
):
    await add_node()
    caplog.clear()
    caplog.set_level(logging.INFO, logger="custom_components.hostwatch.release")
    manager = get_release_manager(hass)
    for payload in (SIGNED_RELEASE, None, [], {"tag_name": "v1", "assets": {}}, SIGNED_RELEASE):
        aioclient_mock.clear_requests()
        if payload is None:
            aioclient_mock.get(AGENT_RELEASE_LATEST_URL, exc=ClientConnectionError("offline"))
        else:
            aioclient_mock.get(AGENT_RELEASE_LATEST_URL, json=payload)
        if payload is SIGNED_RELEASE:
            await call(hass, "refresh_agent_updates", response=False)
            assert manager.last_error is None
        else:
            with pytest.raises(HomeAssistantError) as err:
                await call(hass, "refresh_agent_updates", response=False)
            assert err.value.translation_key == "release_refresh_failed"
            assert manager.last_error
        assert manager.release["version"] == "2026.12.2"
    assert sum("Cannot refresh" in record.message for record in caplog.records) == 1
    assert sum("Restored access" in record.message for record in caplog.records) == 2


@pytest.mark.parametrize("contents", [None, "not json", "[]"])
async def test_notification_translation_fallback(hass, add_node, tmp_path, contents):
    if contents is not None:
        (tmp_path / "en.json").write_text(contents, encoding="utf-8")
    with patch.object(notifications, "TRANSLATIONS_DIR", tmp_path):
        await add_node("test")
    with patch("homeassistant.components.persistent_notification.async_create") as notify:
        await call(hass, "get_apt_summary")
        assert notify.call_args.kwargs["title"] == "HostWatch APT Summary"


def test_unreadable_notification_translation(tmp_path):
    (tmp_path / "en.json").mkdir()
    with patch.object(notifications, "TRANSLATIONS_DIR", tmp_path):
        assert notifications._load_notification_translations_file("en") == {}


async def test_summary_rejects_target_without_saved_node(hass, add_node):
    entry = await add_node("test")
    device = get_device(hass, entry, "test")
    await get_storage(hass).async_delete_node("test")
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "get_apt_summary", device_id=device.id)
    assert err.value.translation_key == "no_matching_hostwatch_nodes"
