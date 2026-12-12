"""Device registry helpers for HostWatch."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN, MAINTENANCE_PANEL_PATH


def hostwatch_device_info(node: dict[str, Any]) -> DeviceInfo:
    """Build shared HostWatch device metadata."""
    node_id = node["node_id"]
    platform = node.get("platform", {})
    raspberry_model = platform.get("raspberry_model")
    cpu_model = platform.get("cpuModel")
    cpu_cores = platform.get("cpuCores")
    if raspberry_model:
        model = "Raspberry Pi"
        hw_version = raspberry_model
    elif cpu_model and cpu_cores:
        model = platform.get("os", "Linux Host")
        hw_version = f"{cpu_model} ({cpu_cores} cores)"
    else:
        model = platform.get("os", "Linux Host")
        hw_version = cpu_model
    return DeviceInfo(
        identifiers={(DOMAIN, node_id)},
        name=f"HostWatch {node.get('node_name', node_id)}",
        manufacturer="HostWatch",
        model=model,
        sw_version=platform.get("osRelease"),
        hw_version=hw_version,
        configuration_url=f"homeassistant://{MAINTENANCE_PANEL_PATH}/{quote(node_id, safe='')}",
    )
