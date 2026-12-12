"""Exercise authenticated webhook delivery, receipts and downgrade prevention."""

import json

import pytest
from cryptography.exceptions import InvalidTag
from test_setup import post

from custom_components.hostwatch.storage import get_storage
from custom_components.hostwatch.transport import seal, transport_key, unseal


async def test_delivery(hass, add_node):
    entry = await add_node()
    node = entry.data
    secret = node["node_secret"]
    poll = "command_poll_webhook_id"
    result = "command_result_webhook_id"
    storage = get_storage(hass)
    run = await storage.async_create_command_run("test", "agent_update", maintenance=False)

    async def exchange(route, data):
        response = await post(hass, node, route, {"v": 2, "challenge": True})
        challenge = json.loads(response.body)["challenge"]
        request = seal(transport_key(secret, node[route], "request"), challenge, data)
        request["challenge"] = challenge
        invalid = request | {"box": "AAAA" + request["box"][4:]}
        assert (await post(hass, node, route, invalid)).status == 401
        reply = await post(hass, node, route, request)
        assert reply.status == 200
        assert (await post(hass, node, route, request)).status == 401
        key = transport_key(secret, node[route], "response")
        with pytest.raises(InvalidTag):
            unseal(key, "different request", json.loads(reply.body))
        return unseal(key, request["box"][:16], json.loads(reply.body))

    command = (await exchange(poll, {}))["command"]
    assert command["run_id"] == run["id"]
    assert storage.get_node("test")["secure_transport"]
    assert (await post(hass, node, poll, {"node_secret": secret})).status == 401
    assert (await exchange(poll, {}))["command"] == command
    await exchange(result, {"event": "received", "command_id": command["id"]})
    assert (await exchange(poll, {}))["command"] is None
    await hass.config_entries.async_reload(entry.entry_id)
    assert (await post(hass, node, poll, {"node_secret": secret})).status == 401


def test_reject_bad_envelopes():
    for message in ({}, {"v": 2, "box": ""}, seal(bytes(32), "binding", [])):
        with pytest.raises(ValueError):
            unseal(bytes(32), "binding", message)
