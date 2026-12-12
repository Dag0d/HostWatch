"""Button platform for HostWatch nodes."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .device import hostwatch_device_info
from .entity_ids import suggested_object_id
from .runtime import HostWatchConfigEntry
from .storage import get_storage

PARALLEL_UPDATES = 1

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class HostWatchButtonDescription(ButtonEntityDescription):
    action: str


BASE_BUTTONS: tuple[HostWatchButtonDescription, ...] = (
    HostWatchButtonDescription(
        key="maintenance_mode",
        translation_key="maintenance_mode",
        name="Enable Maintenance Mode",
        entity_category=EntityCategory.CONFIG,
        action="enable_maintenance",
    ),
)

BUTTONS: tuple[HostWatchButtonDescription, ...] = BASE_BUTTONS


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HostWatchConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    node = entry.runtime_data.get_state()
    async_add_entities(
        HostWatchButton(hass, entry, description, node)
        for description in BUTTONS
    )


class HostWatchButton(ButtonEntity):
    """Queue a HostWatch command for a node."""

    entity_description: HostWatchButtonDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: HostWatchConfigEntry,
        description: HostWatchButtonDescription,
        node: dict,
    ) -> None:
        self.hass = hass
        self.entity_description = description
        self._node = node
        self._node_id = entry.data["node_id"]
        self._runtime = entry.runtime_data
        self._attr_unique_id = f"{self._node_id}_{description.key}"
        self._attr_device_info = hostwatch_device_info(node)

    @property
    def suggested_object_id(self) -> str | None:
        """Return the object ID used for initial and reset entity ID generation."""
        return suggested_object_id(self._node, self.entity_description.key)

    async def async_press(self) -> None:
        context = self._context
        if context and context.user_id:
            user = await self.hass.auth.async_get_user(context.user_id)
            if not user or not user.is_admin:
                raise Unauthorized(context=context)
        if self.entity_description.action == "enable_maintenance":
            enabled_until = await get_storage(self.hass).async_enable_maintenance(self._node_id)
            if enabled_until is not None:
                self._runtime.update({"maintenance": {"enabled_until": enabled_until}})
                _LOGGER.info("Maintenance mode enabled for node %s until %s", self._node_id, enabled_until)
            return
