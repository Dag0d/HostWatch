"""Shared Home Assistant test helpers."""

from homeassistant.helpers import device_registry as dr

from custom_components.hostwatch.const import DOMAIN


def get_device(hass, entry, node_id):
    """Find a HostWatch device inside its config entry."""
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return next(device for device in devices if (DOMAIN, node_id) in device.identifiers)
