"""Exercise actual HTTP transport when the sibling agent checkout is available."""

import importlib.util
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from custom_components.hostwatch.storage import get_storage


@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_live_agent(hass, add_node, hass_client_no_auth, tmp_path):
    source = Path(__file__).resolve().parents[2] / "HostWatch-Agent/agent/hostwatch_agent.py"
    if not source.exists():
        pytest.skip("Agent checkout is not present")
    spec = importlib.util.spec_from_file_location("hostwatch_agent", source)
    agent = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {spec.name: agent}):
        await hass.async_add_executor_job(spec.loader.exec_module, agent)
    entry = await add_node()
    client = await hass_client_no_auth()
    node = entry.data

    def endpoint(kind):
        return str(client.make_url("/api/webhook/" + node[kind + "_webhook_id"]))

    config = agent.AgentConfig(
        "node", "uid", node_secret=node["node_secret"],
        command_poll_webhook_url=endpoint("command_poll"),
        command_result_webhook_url=endpoint("command_result"),
    )
    store = get_storage(hass)
    await store.async_enable_maintenance("test")
    run = await store.async_create_command_run("test", "show_vpn_recovery_history")
    with patch.object(agent, "DEFAULT_STATE_PATH", tmp_path / "state.json"):
        collector = await hass.async_add_executor_job(agent.SystemMetricsCollector, config)
        await hass.async_add_executor_job(agent.poll_commands, config, collector)
    assert entry.runtime_data.secure
    assert store.get_node("test")["pending_commands"] == []
    assert store.get_command_run("test", run["id"])["status"] == "completed"
    assert entry.runtime_data.get_command_output(run["id"])
