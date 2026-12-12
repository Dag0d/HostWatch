"""Authorization, bounded history and dispatch deadlines."""

from unittest.mock import patch

import pytest
from homeassistant.auth.const import GROUP_ID_USER
from pytest_homeassistant_custom_component.common import MockUser
from homeassistant.core import Context
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er

from custom_components.hostwatch.const import DOMAIN
from custom_components.hostwatch.storage import get_storage
from test_setup import post


async def test_non_admin(hass, add_node):
    await add_node()
    button = er.async_get(hass).async_get_entity_id("button", DOMAIN, "test_maintenance_mode")
    group = await hass.auth.async_get_group(GROUP_ID_USER)
    user = MockUser(groups=[group]).add_to_hass(hass)
    context = Context(user_id=user.id)
    for domain, action, data in [
        ("button", "press", {"entity_id": button}),
        (DOMAIN, "refresh_agent_updates", {}),
        (DOMAIN, "prepare_apt_updates", {}),
    ]:
        with pytest.raises(Unauthorized):
            await hass.services.async_call(domain, action, data, context=context, blocking=True)
    assert not get_storage(hass).is_maintenance_enabled("test")


async def test_expiry(hass, add_node):
    await add_node()
    store = get_storage(hass)
    assert await store.async_create_command_run("test", "reboot") is None
    with pytest.raises(ValueError):
        await store.async_create_command_run("test", "reboot", maintenance=False)
    await store.async_enable_maintenance("test")
    run = await store.async_create_command_run("test", "reboot")
    await store.async_patch_node("test", {"maintenance": {"enabled_until": None}})
    assert await store.async_pop_next_command("test") is None
    assert store.get_command_run("test", run["id"])["status"] == "expired"
    native = await store.async_create_command_run("test", "agent_update", maintenance=False)
    queue = store.get_node("test")["pending_commands"]
    queue[0]["expires_at"] = "2001-01-01T00:00:00Z"
    await store.async_patch_node("test", {"pending_commands": queue})
    await store.async_expire_commands()
    assert store.get_command_run("test", native["id"])["status"] == "expired"
    assert await store.async_pop_next_command("test") is None


async def test_output_limits(hass, add_node):
    entry = await add_node()
    runtime = entry.runtime_data
    await post(hass, entry.data, "command_result_webhook_id", {
        "node_secret": entry.data["node_secret"], "run_id": "unknown", "output": "ignored",
    })
    assert runtime.get_command_output("unknown") is None
    for i in range(11):
        runtime.set_command_output(str(i), "a" * 150000)
    assert runtime.get_command_output("0") is None
    assert len(runtime.get_command_output("10")) == 131072
    runtime.prune_outputs({"10": {}})
    assert runtime.get_command_output("9") is None
    with patch("custom_components.hostwatch.runtime.monotonic", return_value=float("inf")):
        runtime.prune_outputs({"10": {}})
    assert runtime.get_command_output("10") is None
