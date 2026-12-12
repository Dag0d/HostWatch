"""In-memory runtime state for HostWatch nodes."""

from __future__ import annotations

import logging
from time import monotonic
from copy import deepcopy
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import DOMAIN, MAX_COMMAND_RUNS_PER_NODE, SIGNAL_NODE_UPDATED

_LOGGER = logging.getLogger(__name__)


class HostWatchRuntime:
    """Keep latest node state in memory for push-updated entities."""

    def __init__(self, hass: HomeAssistant, node: dict[str, Any]) -> None:
        self.hass = hass
        self.node_id = node["node_id"]
        self._state = deepcopy(node)
        self.secure = bool(node.get("secure_transport"))
        self.challenges: dict[str, tuple[str, float]] = {}
        self._command_outputs: dict[str, tuple[float, str]] = {}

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
        self.set_command_output(run_id, (self.get_command_output(run_id) or "") + output)

    def set_command_output(self, run_id: str, output: str) -> None:
        """Replace transient command output with a node-provided snapshot."""
        self._command_outputs.pop(run_id, None)
        if len(self._command_outputs) >= MAX_COMMAND_RUNS_PER_NODE:
            del self._command_outputs[next(iter(self._command_outputs))]
        self._command_outputs[run_id] = (monotonic() + 600, output[-131072:])

    def prune_outputs(self, runs: dict) -> None:
        """Drop expired and unreferenced output."""
        for key, (deadline, _) in list(self._command_outputs.items()):
            if key not in runs or deadline <= monotonic():
                del self._command_outputs[key]

    def get_command_output(self, run_id: str) -> str | None:
        """Return transient command output if available."""
        entry = self._command_outputs.get(run_id)
        return entry[1] if entry and entry[0] > monotonic() else None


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
