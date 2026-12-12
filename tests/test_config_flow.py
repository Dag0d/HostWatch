"""Exercise pairing through Home Assistant's config flow manager."""

from ipaddress import ip_address
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp import ClientConnectionError
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    SOURCE_SSDP,
    SOURCE_USER,
    SOURCE_ZEROCONF,
)
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hostwatch.const import (
    AGENT_RELEASE_LATEST_URL,
    DEFAULT_PORT,
    DOMAIN,
)
from custom_components.hostwatch.storage import get_storage

HOST = "192.0.2.10"
BASE_URL = f"https://{HOST}:{DEFAULT_PORT}/api/hostwatch/pairing"
NODE_UID = "f1b650cc-73f3-4753-97a3-4f08daf2d94b"
NODE_NAME = "Test Node"
HA_URL = "http://192.0.2.20:8123"
CODE = "a" * 64 + "." + "b" * 32
PAIRING_INFO = {"node_uid": NODE_UID, "node_name": NODE_NAME, "protocol": 2}


def mock_pairing(mock, *, info=PAIRING_INFO):
    mock.get(f"{BASE_URL}/info", json=info)
    mock.post(f"{BASE_URL}/request", json={"request_id": "test-request"})
    mock.post(f"{BASE_URL}/complete", json={"status": "paired", "capabilities": {"apt": True}})


def reset_requests(mock):
    mock.clear_requests()
    mock.get(AGENT_RELEASE_LATEST_URL, json={})


def ssdp(location, *, usn="uuid:discovery-id", upnp=None):
    return SsdpServiceInfo(
        ssdp_usn=usn, ssdp_st="urn:hostwatch:device:HostWatchNode:1",
        ssdp_location=location, upnp=upnp or {},
    )


def zeroconf(port):
    return ZeroconfServiceInfo(
        ip_address=ip_address(HOST), ip_addresses=[ip_address(HOST)], port=port,
        hostname="test-node.local.", type="_hostwatch._tcp.local.",
        name="Test Node._hostwatch._tcp.local.", properties={},
    )


async def test_invalid_pairing_code(hass):
    result = await hass.config_entries.flow.async_configure(
        await start_manual(hass), {"host": HOST, "port": DEFAULT_PORT, "pairing_code": "a.b"}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def start_manual(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "manual"
    return result["flow_id"]


async def submit_manual(hass, flow_id):
    return await hass.config_entries.flow.async_configure(
        flow_id, {"pairing_code": CODE, "host": HOST, "port": DEFAULT_PORT}
    )


@pytest.mark.parametrize(
    ("mode", "ha_url"),
    [("local", HA_URL), ("external", "https://ha.example.com")],
)
async def test_manual_pairing(hass, aioclient_mock, mode, ha_url):
    hass.config.internal_url = HA_URL
    hass.config.external_url = "https://ha.example.com"
    mock_pairing(aioclient_mock, info=PAIRING_INFO | {"ha_url_mode": mode})

    result = await submit_manual(hass, await start_manual(hass))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.unique_id == NODE_UID
    assert entry.title == NODE_NAME
    assert get_storage(hass).get_node(entry.data["node_id"])["capabilities"] == {"apt": True}
    pairing_request = next(call for call in aioclient_mock.mock_calls if call[1].path.endswith("/complete"))
    assert pairing_request[2]["ha_url"] == ha_url
    assert pairing_request[2]["metrics_webhook_url"].startswith(f"{ha_url}/api/webhook/")


@pytest.mark.parametrize(
    "failure", ["network", "timeout", "no_ha_url", "missing_uid", "bad_request", "pending"]
)
async def test_manual_error_and_recovery(hass, aioclient_mock, failure):
    hass.config.internal_url = HA_URL
    flow_id = await start_manual(hass)
    if failure in ("network", "timeout"):
        error = ClientConnectionError() if failure == "network" else TimeoutError()
        aioclient_mock.get(f"{BASE_URL}/info", exc=error)
    elif failure == "no_ha_url":
        aioclient_mock.get(f"{BASE_URL}/info", json=PAIRING_INFO | {"ha_url_mode": "external"})
    elif failure == "missing_uid":
        aioclient_mock.get(f"{BASE_URL}/info", json={"node_name": NODE_NAME})
    else:
        aioclient_mock.get(f"{BASE_URL}/info", json=PAIRING_INFO)
        aioclient_mock.post(f"{BASE_URL}/request", json={"request_id": "test-request"})
        aioclient_mock.post(f"{BASE_URL}/complete", status=409 if failure == "pending" else 400)

    with patch("custom_components.hostwatch.config_flow.PAIRING_APPROVAL_WAIT_SECONDS", 1):
        result = await submit_manual(hass, flow_id)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        "base": "approval_pending" if failure == "pending" else "cannot_connect"
    }
    assert not hass.config_entries.async_entries(DOMAIN)
    reset_requests(aioclient_mock)
    mock_pairing(aioclient_mock)
    result = await submit_manual(hass, flow_id)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == NODE_UID


@pytest.mark.parametrize(
    ("source", "discovery"),
    [
        (SOURCE_ZEROCONF, zeroconf(None)),
        (SOURCE_ZEROCONF, zeroconf(DEFAULT_PORT)),
        (SOURCE_SSDP, ssdp(f"http://{HOST}:48222/description.xml")),
        (SOURCE_SSDP, ssdp("http://192.0.2.11:48222/description.xml",
                          upnp={"presentationURL": f"https://{HOST}", "friendlyName": NODE_NAME})),
        (SOURCE_SSDP, ssdp(f"http://{HOST}", usn="",
                          upnp={"presentationURL": f"/:{DEFAULT_PORT}"})),
    ],
)
async def test_discovered_pairing(hass, aioclient_mock, source, discovery):
    hass.config.internal_url = HA_URL
    mock_pairing(aioclient_mock)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": source}, data=discovery)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovered"
    assert "pairing_code" not in result["description_placeholders"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"pairing_code": CODE})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == NODE_UID


@pytest.mark.parametrize("location", [None, "/", f"http://{HOST}:bad"])
async def test_invalid_ssdp_location(hass, location):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_SSDP}, data=ssdp(location)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


@pytest.mark.parametrize("failure", ["preview", "missing_preview_uid", "pending"])
async def test_discovered_pairing_recovers(hass, aioclient_mock, failure):
    hass.config.internal_url = HA_URL
    if failure == "preview":
        aioclient_mock.get(f"{BASE_URL}/info", exc=ClientConnectionError())
    elif failure == "missing_preview_uid":
        aioclient_mock.get(f"{BASE_URL}/info", json={})
    else:
        aioclient_mock.get(f"{BASE_URL}/info", json=PAIRING_INFO)
        aioclient_mock.post(f"{BASE_URL}/request", json={"request_id": "test-request"})
        aioclient_mock.post(f"{BASE_URL}/complete", status=409)

    form = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=zeroconf(DEFAULT_PORT)
    )
    if failure != "missing_preview_uid":
        with patch("custom_components.hostwatch.config_flow.PAIRING_APPROVAL_WAIT_SECONDS", 1):
            result = await hass.config_entries.flow.async_configure(form["flow_id"], {"pairing_code": CODE})
        assert result["errors"] == {"base": "approval_pending" if failure == "pending" else "cannot_connect"}
    reset_requests(aioclient_mock)
    mock_pairing(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(form["flow_id"], {"pairing_code": CODE})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == NODE_UID


@pytest.mark.parametrize("source", [SOURCE_USER, SOURCE_ZEROCONF, SOURCE_SSDP])
async def test_duplicate_node_is_rejected(hass, aioclient_mock, source):
    MockConfigEntry(domain=DOMAIN, unique_id=NODE_UID).add_to_hass(hass)
    mock_pairing(aioclient_mock)
    if source == SOURCE_USER:
        result = await submit_manual(hass, await start_manual(hass))
    else:
        discovery = zeroconf(DEFAULT_PORT) if source == SOURCE_ZEROCONF else ssdp(
            f"http://{HOST}:48222/description.xml", usn=NODE_UID
        )
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": source}, data=discovery)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert not any(call[0] == "POST" for call in aioclient_mock.mock_calls)


async def test_pairing_waits_for_local_approval(hass, aioclient_mock):
    hass.config.internal_url = HA_URL
    aioclient_mock.get(f"{BASE_URL}/info", json=PAIRING_INFO)
    aioclient_mock.post(f"{BASE_URL}/request", json={"request_id": "test-request"})
    aioclient_mock.post(f"{BASE_URL}/complete", status=409)

    async def approve(_delay):
        reset_requests(aioclient_mock)
        aioclient_mock.post(f"{BASE_URL}/complete", json={"status": "paired"})

    with patch("custom_components.hostwatch.config_flow.asyncio.sleep", AsyncMock(side_effect=approve)):
        result = await submit_manual(hass, await start_manual(hass))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == NODE_UID


@pytest.mark.parametrize("source", [SOURCE_REAUTH, SOURCE_RECONFIGURE])
async def test_repair_keeps_entry_and_entities(hass, aioclient_mock, source):
    hass.config.internal_url = HA_URL
    mock_pairing(aioclient_mock)
    original = await submit_manual(hass, await start_manual(hass))
    entry = original["result"]
    await hass.async_block_till_done()
    node_id = entry.data["node_id"]
    storage = get_storage(hass)
    prior = dict(entry.data)
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("binary_sensor", DOMAIN, f"{node_id}_online")
    registry.async_update_entity(entity_id, new_entity_id="binary_sensor.custom_node_status")
    if source == SOURCE_REAUTH:
        await storage.async_delete_node(node_id)
        assert not await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        flow = hass.config_entries.flow.async_progress_by_handler(DOMAIN)[0]
    else:
        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": source, "entry_id": entry.entry_id}
        )
    reset_requests(aioclient_mock)
    aioclient_mock.get(f"{BASE_URL}/info", exc=ClientConnectionError())
    failed = await submit_manual(hass, flow["flow_id"])
    assert failed["step_id"] == "reauth_confirm"
    assert failed["errors"] == {"base": "cannot_connect"}
    assert entry.data == prior

    reset_requests(aioclient_mock)
    mock_pairing(aioclient_mock)
    result = await submit_manual(hass, flow["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == f"{source}_successful"
    await hass.async_block_till_done()
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert entry.data["node_id"] == node_id
    assert entry.data["node_secret"] != prior["node_secret"]
    assert entry.data["heartbeat_webhook_id"] != prior["heartbeat_webhook_id"]
    assert storage.get_node(node_id)["node_secret"] == entry.data["node_secret"]
    assert registry.async_get("binary_sensor.custom_node_status").config_entry_id == entry.entry_id
    _method, _url, payload, _headers = next(
        call for call in aioclient_mock.mock_calls if call[1].path.endswith("/complete")
    )
    assert payload["node_id"] == node_id


async def test_repair_rejects_different_node_before_request(hass, aioclient_mock):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=NODE_UID, data={"node_id": "original"})
    entry.add_to_hass(hass)
    mock_pairing(aioclient_mock, info=PAIRING_INFO | {"node_uid": "different"})
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )
    result = await submit_manual(hass, flow["flow_id"])
    assert result["reason"] == "unique_id_mismatch"
    assert not any(call[0] == "POST" for call in aioclient_mock.mock_calls)
