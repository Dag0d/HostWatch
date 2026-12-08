"""Home Assistant fixtures for HostWatch."""

from unittest.mock import patch

import pytest
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hostwatch.const import (
    AGENT_RELEASE_LATEST_URL,
    DOMAIN,
    NODE_WEBHOOKS,
)
from custom_components.hostwatch.storage import get_storage


@pytest.fixture(autouse=True)
def hostwatch_hass(enable_custom_integrations, aioclient_mock):
    """Load the local integration without calling GitHub."""
    aioclient_mock.get(AGENT_RELEASE_LATEST_URL, json={})
    # SSDP discovery tests inject HA discovery events without opening a socket.
    with patch("homeassistant.components.ssdp.async_setup", return_value=True):
        yield


@pytest.fixture
async def add_node(hass):
    """Set up a HostWatch entry with realistic persisted credentials."""
    assert await async_setup_component(hass, DOMAIN, {})

    async def add(name="test", **state):
        data = {
            "node_id": name,
            "node_name": name,
            "node_secret": f"{name}-secret",
            "online": False,
            **{key: f"{name}-{key}" for key in NODE_WEBHOOKS},
            **state,
        }
        await get_storage(hass).async_upsert_node(data)
        entry = MockConfigEntry(domain=DOMAIN, title=name, unique_id=name, data=data)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    return add
