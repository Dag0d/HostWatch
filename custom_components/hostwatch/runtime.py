"""In-memory runtime state for HostWatch nodes."""

from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import DOMAIN, SIGNAL_NODE_UPDATED

_LOGGER = logging.getLogger(__name__)


class HostWatchRuntime:
    """Keep latest node state in memory for push-updated entities."""

    def __init__(self, hass: HomeAssistant, node: dict[str, Any]) -> None:
        self.hass = hass
        self.node_id = node["node_id"]
        self._state = deepcopy(node)
        self._command_outputs: dict[str, str] = {}

    def get_state(self) -> dict[str, Any]:
        """Return the latest known state for a node."""
        return deepcopy(self._state)

    @property
    def online(self) -> bool:
        """Return whether the node is reachable."""
        return self._state.get("online") is True

    def update(self, patch: dict[str, Any]) -> None:
        """Merge a patch into node state and notify listeners."""
        was_online = self.online
        was_seen = self._state.get("last_seen") is not None
        _deep_merge(self._state, deepcopy(patch))
        if self.online != was_online:
            name = self._state.get("node_name", self.node_id)
            if not self.online:
                _LOGGER.info("Lost contact with HostWatch node %s", name)
            elif was_seen:
                _LOGGER.info("Restored contact with HostWatch node %s", name)
        async_dispatcher_send(self.hass, SIGNAL_NODE_UPDATED.format(node_id=self.node_id))

    def append_command_output(self, run_id: str, output: str) -> None:
        """Keep command output only in memory for currently open maintenance pages."""
        self._command_outputs[run_id] = self._command_outputs.get(run_id, "") + output

    def set_command_output(self, run_id: str, output: str) -> None:
        """Replace transient command output with a node-provided snapshot."""
        self._command_outputs[run_id] = output

    def get_command_output(self, run_id: str) -> str | None:
        """Return transient command output if available."""
        return self._command_outputs.get(run_id)


def _deep_merge(target: dict[str, Any], patch: dict[str, Any]) -> None:
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _deep_merge(target[key], value)
            continue
        target[key] = value


type HostWatchConfigEntry = ConfigEntry[HostWatchRuntime]


def get_node_runtime(hass: HomeAssistant, node_id: str) -> HostWatchRuntime | None:
    """Find the runtime for a loaded node from a domain-level handler."""
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        if entry.data.get("node_id") == node_id:
            return entry.runtime_data
    return None
