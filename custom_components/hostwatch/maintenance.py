"""Admin-only maintenance UI and API for HostWatch nodes."""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from homeassistant.components import panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)

try:
    from probatio import Optional, Required
except ImportError:  # Home Assistant 2026.4 uses voluptuous.
    from voluptuous import Optional, Required

from .const import (
    DOMAIN,
    MAINTENANCE_PANEL_PATH,
    SIGNAL_COMMAND_RUN_UPDATED,
)
from .runtime import get_node_runtime
from .storage import get_storage

PANEL_TRANSLATIONS_DIR = Path(__file__).with_name("panel_translations")
PANEL_MODULE_URL = "/api/hostwatch/panel/maintenance-v1.js"

COMMANDS: dict[str, dict[str, Any]] = {
    "refresh_apt_check": {
        "section": "apt",
        "label_key": "command_refresh_apt_check",
        "critical": False,
    },
    "apt_upgrade": {
        "section": "apt",
        "label_key": "command_apt_upgrade",
        "critical": True,
    },
    "refresh_bootloader_check": {
        "section": "eeprom",
        "label_key": "command_refresh_bootloader_check",
        "critical": False,
        "requires_raspberry_pi_bootloader": True,
    },
    "set_eeprom_track": {
        "section": "eeprom",
        "label_key": "command_set_eeprom_track",
        "confirmation_key": "confirm_set_eeprom_track",
        "critical": True,
        "requires_raspberry_pi_bootloader": True,
        "input": {
            "name": "track",
            "type": "select",
            "label_key": "input_release_track",
            "options": [
                {"value": "default", "label_key": "option_default"},
                {"value": "latest", "label_key": "option_latest"},
            ],
        },
    },
    "set_eeprom_flashrom": {
        "section": "eeprom",
        "label_key": "command_set_eeprom_flashrom",
        "confirmation_key": "confirm_set_eeprom_flashrom",
        "critical": True,
        "requires_raspberry_pi_5": True,
        "input": {
            "name": "use_flashrom",
            "type": "select",
            "label_key": "input_live_flashing",
            "options": [
                {"value": "0", "label_key": "option_disabled"},
                {"value": "1", "label_key": "option_enabled"},
            ],
        },
    },
    "bootloader_upgrade": {
        "section": "eeprom",
        "label_key": "command_bootloader_upgrade",
        "confirmation_key": "confirm_bootloader_upgrade",
        "critical": True,
        "requires_raspberry_pi_bootloader": True,
    },
    "show_vpn_recovery_history": {
        "section": "vpn",
        "label_key": "command_show_vpn_recovery_history",
        "critical": False,
        "requires_vpn": True,
    },
    "reboot": {
        "section": "power",
        "label_key": "command_reboot",
        "critical": True,
    },
    "shutdown": {
        "section": "power",
        "label_key": "command_shutdown",
        "critical": True,
    },
}

SECTIONS: dict[str, dict[str, str]] = {
    "apt": {"label_key": "section_apt"},
    "eeprom": {"label_key": "section_eeprom"},
    "vpn": {"label_key": "section_vpn"},
    "power": {"label_key": "section_power"},
}


async def async_setup_maintenance(hass: HomeAssistant) -> None:
    """Register the bundled frontend and its commands without YAML setup."""
    hass.data.setdefault(DOMAIN, {})
    if hass.data[DOMAIN].get("maintenance_registered"):
        return
    await hass.http.async_register_static_paths([
        StaticPathConfig(PANEL_MODULE_URL, str(Path(__file__).with_name("maintenance-panel.js")), False)
    ])
    for handler in (_ws_nodes, _ws_state, _ws_command, _ws_output, _ws_subscribe, _ws_translations):
        websocket_api.async_register_command(hass, handler)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=MAINTENANCE_PANEL_PATH,
        webcomponent_name="hostwatch-maintenance-panel",
        sidebar_title="HostWatch",
        sidebar_icon="mdi:lan-connect",
        module_url=PANEL_MODULE_URL,
        require_admin=True,
    )
    hass.data[DOMAIN]["maintenance_registered"] = True


def async_notify_command_run_updated(hass: HomeAssistant, node_id: str) -> None:
    """Notify open maintenance pages that command state changed."""
    async_dispatcher_send(hass, SIGNAL_COMMAND_RUN_UPDATED.format(node_id=node_id))


def get_available_commands(node: dict[str, Any]) -> list[dict[str, Any]]:
    """Return commands available for this node."""
    commands: list[dict[str, Any]] = []
    for command_type, description in COMMANDS.items():
        if description.get("requires_raspberry_pi_bootloader") and not _has_raspberry_pi_bootloader(node):
            continue
        if description.get("requires_raspberry_pi_5") and not _is_raspberry_pi_5(node):
            continue
        if description.get("requires_vpn") and not _is_vpn_node(node):
            continue
        commands.append(
            {
                "type": command_type,
                "section": description["section"],
                "label_key": description["label_key"],
                "confirmation_key": description.get("confirmation_key"),
                "critical": description["critical"],
                "input": _command_input_payload(description.get("input")),
            }
        )
    return commands


def _command_input_payload(input_config: dict[str, Any] | None) -> dict[str, Any] | None:
    if input_config is None:
        return None
    return {
        "name": input_config["name"],
        "type": input_config["type"],
        "label_key": input_config["label_key"],
        "options": [
            {"value": option["value"], "label_key": option["label_key"]}
            for option in input_config.get("options", [])
        ],
    }


def _is_raspberry_pi_5(node: dict[str, Any]) -> bool:
    capabilities = node.get("capabilities", {})
    if capabilities.get("raspberryPi5") is True:
        return True
    platform = node.get("platform", {})
    model = str(platform.get("raspberry_model") or "").lower()
    if "raspberry pi 5" in model:
        return True
    metrics = node.get("metrics", {})
    bootloader = metrics.get("bootloader", {}) if isinstance(metrics, dict) else {}
    return bootloader.get("chip") == "2712"


def _has_raspberry_pi_bootloader(node: dict[str, Any]) -> bool:
    capabilities = node.get("capabilities", {})
    if capabilities.get("raspberryPiBootloader") is True:
        return True
    metrics = node.get("metrics", {})
    bootloader = metrics.get("bootloader", {}) if isinstance(metrics, dict) else {}
    chip = bootloader.get("chip")
    return chip in {"2711", "2712"}


def _is_vpn_node(node: dict[str, Any]) -> bool:
    platform = node.get("platform", {})
    return platform.get("connectionStyle") == "vpn"


def _command_params(command: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any] | None:
    input_config = command.get("input")
    if not input_config:
        return {}
    name = input_config["name"]
    value = payload.get(name)
    allowed = {str(option["value"]) for option in input_config.get("options", [])}
    if str(value) not in allowed:
        return None
    return {name: str(value)}


@websocket_api.websocket_command({"type": "hostwatch/maintenance/nodes"})
@websocket_api.require_admin
@callback
def _ws_nodes(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    nodes = [
        {"id": node["node_id"], "name": node.get("node_name") or node["node_id"]}
        for node in get_storage(hass).iter_nodes()
        if get_node_runtime(hass, node["node_id"]) is not None
    ]
    connection.send_result(msg["id"], sorted(nodes, key=lambda node: node["name"].casefold()))


def _get_node(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> dict | None:
    node_id = msg["node_id"]
    node = get_storage(hass).get_node(node_id)
    if node is None or get_node_runtime(hass, node_id) is None:
        connection.send_error(msg["id"], "not_found", "HostWatch node not found")
        return None
    return node


def _has_maintenance_access(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> bool:
    if get_storage(hass).is_maintenance_enabled(msg["node_id"]):
        return True
    connection.send_error(msg["id"], "maintenance_mode_required", "Maintenance mode is not active")
    return False


@websocket_api.websocket_command({"type": "hostwatch/maintenance/state", Required("node_id"): str})
@websocket_api.require_admin
@callback
def _ws_state(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    if (node := _get_node(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], _state_payload(hass, get_storage(hass), node))


@websocket_api.websocket_command({
    "type": "hostwatch/maintenance/command",
    Required("node_id"): str,
    Required("command_type"): str,
    Optional("confirmation"): str,
    Optional("params"): dict,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_command(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    node = _get_node(hass, connection, msg)
    if node is None or not _has_maintenance_access(hass, connection, msg):
        return
    command_type = msg["command_type"]
    command = next((item for item in get_available_commands(node) if item["type"] == command_type), None)
    if command is None:
        connection.send_error(msg["id"], "unsupported_command", "Command is not supported on this node")
        return
    if command["critical"] and msg.get("confirmation") != command_type:
        connection.send_error(msg["id"], "confirmation_required", "Command confirmation is required")
        return
    params = _command_params(command, msg.get("params", {}))
    if params is None:
        connection.send_error(msg["id"], "invalid_command_parameters", "Invalid command parameters")
        return
    node_id = msg["node_id"]
    run = await get_storage(hass).async_create_command_run(node_id, command_type, params=params)
    if run is None:
        connection.send_error(msg["id"], "not_found", "HostWatch node not found")
        return
    async_notify_command_run_updated(hass, node_id)
    connection.send_result(msg["id"], {"run": run})


@websocket_api.websocket_command({
    "type": "hostwatch/maintenance/output",
    Required("node_id"): str,
    Required("run_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_output(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    if _get_node(hass, connection, msg) is None or not _has_maintenance_access(hass, connection, msg):
        return
    node_id = msg["node_id"]
    run_id = msg["run_id"]
    storage = get_storage(hass)
    run = storage.get_command_run(node_id, run_id)
    if run is None:
        connection.send_error(msg["id"], "not_found", "Unknown command run")
        return
    runtime = get_node_runtime(hass, node_id)
    if runtime is not None and (output := runtime.get_command_output(run_id)) is not None:
        connection.send_result(msg["id"], {"status": "available", "output": output})
        return
    await storage.async_enqueue_command(
        node_id,
        {
            "id": uuid.uuid4().hex,
            "type": "fetch_command_output",
            "target_run_id": run_id,
            "target_command_type": run["command_type"],
            "requested_at": datetime.now(UTC).isoformat(),
        },
    )
    connection.send_result(msg["id"], {"status": "requested"})


@websocket_api.websocket_command({"type": "hostwatch/maintenance/subscribe", Required("node_id"): str})
@websocket_api.require_admin
@callback
def _ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    if _get_node(hass, connection, msg) is None:
        return

    @callback
    def notify_update() -> None:
        # Only send an invalidation. State and output checks run again on every read.
        connection.send_event(msg["id"], {})

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(
        hass, SIGNAL_COMMAND_RUN_UPDATED.format(node_id=msg["node_id"]), notify_update
    )
    connection.send_result(msg["id"])


@websocket_api.websocket_command({"type": "hostwatch/maintenance/translations", Required("language"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_translations(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    language = _normalize_language_tag(msg["language"])
    translations = await hass.async_add_executor_job(_load_panel_translations, language)
    connection.send_result(msg["id"], translations)


def _state_payload(hass: HomeAssistant, storage: Any, node: dict[str, Any]) -> dict[str, Any]:
    node_id = node["node_id"]
    enabled = storage.is_maintenance_enabled(node_id)
    runs = storage.get_recent_command_runs(node_id)
    if enabled and (runtime := get_node_runtime(hass, node_id)) is not None:
        for run in runs:
            if (output := runtime.get_command_output(run["id"])) is not None:
                run["output"] = output
    return {
        "node": {
            "name": node.get("node_name", node_id),
            "online": node.get("online", False),
        },
        "metrics": {"bootloader": node.get("metrics", {}).get("bootloader", {})},
        "maintenance": {
            "enabled": enabled,
            "enabled_until": storage.get_maintenance_enabled_until(node_id),
        },
        "commands": get_available_commands(node),
        "sections": SECTIONS,
        "runs": runs,
        "server_time": datetime.now(UTC).isoformat(),
    }


def _normalize_language_tag(language: str) -> str:
    base = language.strip().replace("_", "-").lower().split("-", 1)[0]
    return base if re.fullmatch(r"[a-z]{2,3}", base) else "en"


def _load_panel_translations(language: str) -> dict[str, str]:
    path = PANEL_TRANSLATIONS_DIR / f"{language}.json"
    if not path.exists():
        path = PANEL_TRANSLATIONS_DIR / "en.json"
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    return {str(key): str(value) for key, value in data.items()}
