"""HostWatch integration setup."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.service import async_register_admin_service

from .const import (
    DOMAIN,
    NODE_OFFLINE_AFTER_SECONDS,
    NODE_WEBHOOKS,
    PLATFORMS,
    SERVICE_GET_APT_SUMMARY,
    SERVICE_GET_BOOTLOADER_SUMMARY,
    SERVICE_PREPARE_APT_UPDATES,
    SERVICE_REFRESH_AGENT_UPDATES,
)
from .maintenance import async_notify_command_run_updated, async_setup_maintenance
from .notifications import (
    async_prepare_notification_language,
    async_validate_notification_translations,
    get_apt_summary,
    get_bootloader_summary,
    get_target_nodes,
)
from .release import async_setup_release_manager, get_release_manager
from .runtime import HostWatchConfigEntry, HostWatchRuntime, get_node_runtime
from .storage import async_ensure_storage, get_storage
from .webhooks import async_register_node_webhooks

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
SUMMARY_SERVICE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_DEVICE_ID): vol.Any(cv.ensure_list, [str]),
        vol.Optional("create_notification", default=True): cv.boolean,
        vol.Optional("include_raw", default=False): cv.boolean,
    }
)
TARGET_SERVICE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_DEVICE_ID): vol.Any(cv.ensure_list, [str]),
    }
)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up HostWatch domain."""
    hass.data.setdefault(DOMAIN, {})
    await async_ensure_storage(hass)
    await async_setup_maintenance(hass)
    await async_setup_release_manager(hass)
    await async_validate_notification_translations(hass)
    if "stale_nodes_unsub" not in hass.data[DOMAIN]:
        async def handle_stale_nodes(now: datetime) -> None:
            await _async_mark_stale_nodes(hass, now)

        hass.data[DOMAIN]["stale_nodes_unsub"] = async_track_time_interval(
            hass,
            handle_stale_nodes,
            timedelta(seconds=15),
            cancel_on_shutdown=True,
        )
    if not hass.services.has_service(DOMAIN, SERVICE_GET_APT_SUMMARY):
        async def handle_get_apt_summary(call: ServiceCall) -> ServiceResponse:
            if call.data["create_notification"]:
                await async_prepare_notification_language(hass)
            response = get_apt_summary(
                hass,
                device_ids=_device_ids_from_call(call),
                include_raw=bool(call.data.get("include_raw", False)),
                create_notification=bool(call.data.get("create_notification", True)),
            )
            return response if call.return_response else None

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_APT_SUMMARY,
            handle_get_apt_summary,
            schema=SUMMARY_SERVICE_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )
    if not hass.services.has_service(DOMAIN, SERVICE_GET_BOOTLOADER_SUMMARY):
        async def handle_get_bootloader_summary(call: ServiceCall) -> ServiceResponse:
            if call.data["create_notification"]:
                await async_prepare_notification_language(hass)
            response = get_bootloader_summary(
                hass,
                device_ids=_device_ids_from_call(call),
                include_raw=bool(call.data.get("include_raw", False)),
                create_notification=bool(call.data.get("create_notification", True)),
            )
            return response if call.return_response else None

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_BOOTLOADER_SUMMARY,
            handle_get_bootloader_summary,
            schema=SUMMARY_SERVICE_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )
    if not hass.services.has_service(DOMAIN, SERVICE_REFRESH_AGENT_UPDATES):
        async def handle_refresh_agent_updates(_call) -> None:
            if not await get_release_manager(hass).async_refresh():
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="release_refresh_failed"
                )

        async_register_admin_service(
            hass,
            DOMAIN,
            SERVICE_REFRESH_AGENT_UPDATES,
            handle_refresh_agent_updates,
        )
    if not hass.services.has_service(DOMAIN, SERVICE_PREPARE_APT_UPDATES):
        async def handle_prepare_apt_updates(call: ServiceCall) -> ServiceResponse:
            nodes = get_target_nodes(hass, _device_ids_from_call(call))
            queued_nodes: list[dict[str, Any]] = []
            storage = get_storage(hass)
            for node in nodes:
                if (
                    node.get("capabilities", {}).get("apt") is False
                    or node.get("metrics", {}).get("updates", {}).get("apt", {}).get("supported") is False
                ):
                    continue
                run = await storage.async_create_command_run(node["node_id"], "prepare_apt_update", maintenance=False)
                if run is None:
                    continue
                async_notify_command_run_updated(hass, node["node_id"])
                queued_nodes.append(
                    {
                        "node_id": node["node_id"],
                        "node_name": node.get("node_name", node["node_id"]),
                        "run_id": run["id"],
                    }
                )
            if not queued_nodes:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="no_apt_targets"
                )
            response = {
                "command_type": "prepare_apt_update",
                "node_count": len(queued_nodes),
                "nodes": queued_nodes,
            }
            return response if call.return_response else None

        async_register_admin_service(
            hass,
            DOMAIN,
            SERVICE_PREPARE_APT_UPDATES,
            handle_prepare_apt_updates,
            schema=TARGET_SERVICE_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )
    return True


def _device_ids_from_call(call: ServiceCall) -> list[str] | None:
    device_ids = call.data.get(ATTR_DEVICE_ID)
    if not device_ids:
        return None
    if isinstance(device_ids, str):
        return [device_ids]
    return [str(device_id) for device_id in device_ids]


async def _async_mark_stale_nodes(hass: HomeAssistant, now: datetime) -> None:
    """Mark nodes offline if no data has arrived within the expected window."""
    storage = get_storage(hass)
    for expired_node in await storage.async_expire_commands():
        async_notify_command_run_updated(hass, expired_node)
    cutoff = now.astimezone(UTC) - timedelta(seconds=NODE_OFFLINE_AFTER_SECONDS)
    for snapshot in storage.iter_nodes():
        node_id = snapshot["node_id"]
        if runtime := get_node_runtime(hass, node_id):
            runtime.prune_outputs(snapshot.get("command_runs", {}))
        # A heartbeat may have arrived while saving an earlier node.
        node = storage.get_node(node_id)
        if node is None or node.get("online") is not True:
            continue
        if _parse_timestamp(node.get("last_seen")) >= cutoff:
            continue
        if runtime := get_node_runtime(hass, node_id):
            runtime.update({"online": False})
        await storage.async_update_status(node_id, online=False)


def _parse_timestamp(value: Any) -> datetime:
    if not isinstance(value, str):
        return datetime.fromtimestamp(0, UTC)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.fromtimestamp(0, UTC)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


async def async_setup_entry(hass: HomeAssistant, entry: HostWatchConfigEntry) -> bool:
    """Set up a HostWatch config entry."""
    node_id = entry.data.get("node_id")
    node = get_storage(hass).get_node(node_id) if isinstance(node_id, str) else None
    if node is None or not _has_valid_pairing(entry, node):
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="invalid_pairing"
        )

    entry.runtime_data = HostWatchRuntime(hass, node)
    async_register_node_webhooks(hass, entry, node)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _has_valid_pairing(entry: ConfigEntry, node: dict[str, Any]) -> bool:
    for key in ("node_secret", *NODE_WEBHOOKS):
        value = node.get(key)
        if not isinstance(value, str) or not value or value != entry.data.get(key):
            return False
    return len({node[key] for key in NODE_WEBHOOKS}) == len(NODE_WEBHOOKS)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a HostWatch config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove a HostWatch config entry and its stored node data."""
    if isinstance(node_id := entry.data.get("node_id"), str):
        await get_storage(hass).async_delete_node(node_id)
