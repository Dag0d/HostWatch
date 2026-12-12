"""Sensor platform for HostWatch nodes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfInformation,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_NODE_UPDATED
from .device import hostwatch_device_info
from .entity_ids import suggested_object_id
from .runtime import HostWatchConfigEntry

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class HostWatchSensorDescription(SensorEntityDescription):
    value_path: tuple[str, ...]
    convert_bytes_to_gb: bool = False
    requires_vpn: bool = False
    value_precision: int | None = None
    half_degree_steps: bool = False


SENSORS: tuple[HostWatchSensorDescription, ...] = (
    HostWatchSensorDescription(
        key="agent_version",
        translation_key="agent_version",
        name="Agent Version",
        value_path=("agent_version",),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    HostWatchSensorDescription(
        key="cpu_usage_percent",
        translation_key="cpu_usage_percent",
        name="CPU Usage",
        native_unit_of_measurement=PERCENTAGE,
        value_path=("metrics", "cpu", "usage_percent"),
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_precision=0,
    ),
    HostWatchSensorDescription(
        key="cpu_load_1m",
        translation_key="cpu_load_1m",
        name="CPU Load 1m",
        value_path=("metrics", "cpu", "load_1m"),
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_precision=1,
    ),
    HostWatchSensorDescription(
        key="cpu_load_5m",
        translation_key="cpu_load_5m",
        name="CPU Load 5m",
        value_path=("metrics", "cpu", "load_5m"),
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_precision=1,
    ),
    HostWatchSensorDescription(
        key="cpu_load_15m",
        translation_key="cpu_load_15m",
        name="CPU Load 15m",
        value_path=("metrics", "cpu", "load_15m"),
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_precision=1,
    ),
    HostWatchSensorDescription(
        key="cpu_temperature_c",
        translation_key="cpu_temperature_c",
        name="CPU Temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_path=("metrics", "temperature", "cpu_celsius"),
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        half_degree_steps=True,
    ),
    HostWatchSensorDescription(
        key="memory_used_percent",
        translation_key="memory_used_percent",
        name="Memory Used",
        native_unit_of_measurement=PERCENTAGE,
        value_path=("metrics", "memory", "used_percent"),
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_precision=0,
    ),
    HostWatchSensorDescription(
        key="memory_total_bytes",
        translation_key="memory_total_bytes",
        name="Memory Total",
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        value_path=("metrics", "memory", "total_bytes"),
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
        convert_bytes_to_gb=True,
    ),
    HostWatchSensorDescription(
        key="memory_used_bytes",
        translation_key="memory_used_bytes",
        name="Memory Used Absolute",
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        value_path=("metrics", "memory", "used_bytes"),
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
        convert_bytes_to_gb=True,
    ),
    HostWatchSensorDescription(
        key="memory_available_bytes",
        translation_key="memory_available_bytes",
        name="Memory Available",
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        value_path=("metrics", "memory", "available_bytes"),
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
        convert_bytes_to_gb=True,
    ),
    HostWatchSensorDescription(
        key="fs_root_used_percent",
        translation_key="fs_root_used_percent",
        name="Root Filesystem Used",
        native_unit_of_measurement=PERCENTAGE,
        value_path=("metrics", "filesystem", "root", "used_percent"),
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_precision=1,
    ),
    HostWatchSensorDescription(
        key="fs_root_total_bytes",
        translation_key="fs_root_total_bytes",
        name="Root Filesystem Total",
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        value_path=("metrics", "filesystem", "root", "total_bytes"),
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
        convert_bytes_to_gb=True,
    ),
    HostWatchSensorDescription(
        key="fs_root_used_bytes",
        translation_key="fs_root_used_bytes",
        name="Root Filesystem Used Absolute",
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        value_path=("metrics", "filesystem", "root", "used_bytes"),
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
        convert_bytes_to_gb=True,
    ),
    HostWatchSensorDescription(
        key="fs_root_available_bytes",
        translation_key="fs_root_available_bytes",
        name="Root Filesystem Available",
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        value_path=("metrics", "filesystem", "root", "available_bytes"),
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
        convert_bytes_to_gb=True,
    ),
    HostWatchSensorDescription(
        key="boot_time",
        translation_key="boot_time",
        name="Last Boot",
        value_path=("metrics", "boot_time"),
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    HostWatchSensorDescription(
        key="apt_upgradable_count",
        translation_key="apt_upgradable_count",
        name="APT Upgradable Packages",
        value_path=("metrics", "updates", "apt", "upgradable_count"),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    HostWatchSensorDescription(
        key="apt_last_checked",
        translation_key="apt_last_checked",
        name="APT Last Check",
        value_path=("metrics", "updates", "apt", "checked_at"),
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    HostWatchSensorDescription(
        key="vpn_reconnects_today",
        translation_key="vpn_reconnects_today",
        name="VPN Reconnects Today",
        value_path=("metrics", "vpn_recovery", "reconnects_today"),
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_vpn=True,
    ),
    HostWatchSensorDescription(
        key="vpn_last_reconnect",
        translation_key="vpn_last_reconnect",
        name="VPN Last Reconnect",
        value_path=("metrics", "vpn_recovery", "last_reconnect_at"),
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.TIMESTAMP,
        requires_vpn=True,
    ),
    HostWatchSensorDescription(
        key="maintenance_mode",
        translation_key="maintenance_mode",
        name="Maintenance Mode",
        value_path=("maintenance", "enabled_until"),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HostWatchConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up HostWatch sensors from a config entry."""
    node_id = entry.runtime_data.node_id
    registry = er.async_get(hass)
    if entity_id := registry.async_get_entity_id("sensor", DOMAIN, f"{node_id}_uptime_seconds"):
        registry.async_remove(entity_id)

    manager = HostWatchSensorManager(hass, entry, async_add_entities)
    await manager.async_initialize(entry.runtime_data.get_state())
    entry.async_on_unload(manager.async_unload)


class HostWatchSensorManager:
    """Add sensor entities only for values the node actually publishes."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: HostWatchConfigEntry,
        async_add_entities: AddEntitiesCallback,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.async_add_entities = async_add_entities
        self.node_id = entry.data["node_id"]
        self._known_keys: set[str] = set()
        self._unsubscribe: Any = None

    async def async_initialize(self, initial_state: dict[str, Any]) -> None:
        self._maybe_add_entities(initial_state)

        @callback
        def handle_update() -> None:
            state = self.entry.runtime_data.get_state()
            self._maybe_add_entities(state)

        self._unsubscribe = async_dispatcher_connect(
            self.hass,
            SIGNAL_NODE_UPDATED.format(node_id=self.node_id),
            handle_update,
        )

    def async_unload(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()

    def _maybe_add_entities(self, state: dict[str, Any]) -> None:
        new_entities: list[SensorEntity] = []
        for description in SENSORS:
            if description.key in self._known_keys:
                continue
            if description.requires_vpn and not _is_vpn_node(state):
                continue
            if description.key not in {"maintenance_mode", "vpn_last_reconnect"} and not _path_has_value(state, description.value_path):
                continue
            self._known_keys.add(description.key)
            new_entities.append(HostWatchSensor(self.hass, self.entry, description, state))
        for interface in _ip_interfaces(state):
            key = f"ip_address_{_slugify(interface)}"
            if key in self._known_keys:
                continue
            self._known_keys.add(key)
            new_entities.append(HostWatchInterfaceIpSensor(self.hass, self.entry, state, interface, key))
        if new_entities:
            self.async_add_entities(new_entities)


class HostWatchSensor(SensorEntity):
    """Representation of a push-updated HostWatch sensor."""

    entity_description: HostWatchSensorDescription
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        hass: HomeAssistant,
        entry: HostWatchConfigEntry,
        description: HostWatchSensorDescription,
        node: dict[str, Any],
    ) -> None:
        self.hass = hass
        self.entity_description = description
        self._node = node
        self._node_id = entry.data["node_id"]
        self._node_name = node["node_name"]
        self._attr_unique_id = f"{self._node_id}_{description.key}"
        self._attr_device_info = hostwatch_device_info(node)
        self._runtime = entry.runtime_data
        self._state = self._runtime.get_state()
        self._attr_available = self._runtime.online
        self._attr_native_value = self._read_native_value()
        self._attr_extra_state_attributes = self._apt_attributes(self._attr_native_value)

    def _apt_attributes(self, value: Any) -> dict[str, int] | None:
        if self.entity_description.key != "apt_upgradable_count":
            return None
        pending = _value_at_path(self._state, ("metrics", "updates", "apt", "not_upgraded_count"))
        if type(value) is not int or type(pending) is not int or min(value, pending) < 0:
            return None
        return {"upgradable": value, "not_upgraded": pending, "total_available": value + pending}

    @property
    def suggested_object_id(self) -> str | None:
        """Return the object ID used for initial and reset entity ID generation."""
        return suggested_object_id(self._node, self.entity_description.key)

    def _read_native_value(self) -> Any:
        """Calculate the value to publish from the latest node state."""
        if self.entity_description.key == "maintenance_mode":
            value = _value_at_path(self._state, self.entity_description.value_path)
            return "on" if _is_future_timestamp(value) else "off"
        if self.entity_description.requires_vpn and not _is_vpn_node(self._state):
            return None

        value = _value_at_path(self._state, self.entity_description.value_path)
        if value is None:
            return None
        if self.entity_description.device_class == SensorDeviceClass.TIMESTAMP:
            if not isinstance(value, str):
                return None
            try:
                timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
            return timestamp if timestamp.tzinfo is not None else timestamp.replace(tzinfo=UTC)
        if isinstance(value, (int, float)):
            if not isfinite(value):
                return None
            if self.entity_description.convert_bytes_to_gb:
                return round(value / (1000**3), 2)
            if self.entity_description.half_degree_steps:
                return round(value * 2) / 2
            if (precision := self.entity_description.value_precision) is not None:
                return round(value, precision) if precision else round(value)
        return value

    async def async_added_to_hass(self) -> None:
        """Subscribe to node updates."""

        @callback
        def handle_update() -> None:
            self._state = self._runtime.get_state()
            value = self._read_native_value()
            available = self._runtime.online
            attributes = self._apt_attributes(value)
            if (
                value != self._attr_native_value
                or available != self._attr_available
                or attributes != self._attr_extra_state_attributes
            ):
                self._attr_extra_state_attributes = attributes
                self._attr_native_value = value
                self._attr_available = available
                self.async_write_ha_state()

        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_NODE_UPDATED.format(node_id=self._node_id),
                handle_update,
            )
        )


class HostWatchInterfaceIpSensor(SensorEntity):
    """IP address sensor for one configured network interface."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        hass: HomeAssistant,
        entry: HostWatchConfigEntry,
        node: dict[str, Any],
        interface: str,
        key: str,
    ) -> None:
        self.hass = hass
        self._node = node
        self._node_id = entry.data["node_id"]
        self._interface = interface
        self._attr_name = f"{interface} IP Address"
        self._attr_unique_id = f"{self._node_id}_{key}"
        self._key = key
        self._attr_device_info = hostwatch_device_info(node)
        self._runtime = entry.runtime_data
        self._state = self._runtime.get_state()
        self._attr_available = self._runtime.online
        self._attr_native_value = self._read_native_value()

    @property
    def suggested_object_id(self) -> str | None:
        """Return the object ID used for initial and reset entity ID generation."""
        return suggested_object_id(self._node, self._key)

    def _read_native_value(self) -> str | None:
        for item in _value_at_path(self._state, ("platform", "ipAddresses")) or []:
            if not isinstance(item, dict):
                continue
            if item.get("interface") == self._interface:
                return item.get("address")
        return None

    async def async_added_to_hass(self) -> None:
        """Subscribe to node updates."""

        @callback
        def handle_update() -> None:
            self._state = self._runtime.get_state()
            value = self._read_native_value()
            available = self._runtime.online
            if (value, available) != (self._attr_native_value, self._attr_available):
                self._attr_native_value = value
                self._attr_available = available
                self.async_write_ha_state()

        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_NODE_UPDATED.format(node_id=self._node_id),
                handle_update,
            )
        )


def _path_has_value(payload: dict[str, Any], path: tuple[str, ...]) -> bool:
    value = _value_at_path(payload, path)
    return value is not None


def _value_at_path(payload: dict[str, Any], path: tuple[str, ...]) -> Any:
    value: Any = payload
    for segment in path:
        if not isinstance(value, dict) or segment not in value:
            return None
        value = value[segment]
    return value


def _ip_interfaces(payload: dict[str, Any]) -> list[str]:
    interfaces: list[str] = []
    for item in _value_at_path(payload, ("platform", "ipAddresses")) or []:
        if not isinstance(item, dict) or not item.get("address"):
            continue
        interface = item.get("interface") or "Primary"
        if interface not in interfaces:
            interfaces.append(interface)
    return interfaces


def _is_vpn_node(payload: dict[str, Any]) -> bool:
    return _value_at_path(payload, ("platform", "connectionStyle")) == "vpn"


def _slugify(value: str) -> str:
    return "".join(char.lower() if char.isalnum() else "_" for char in value).strip("_") or "primary"


def _is_future_timestamp(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed > datetime.now(UTC)
