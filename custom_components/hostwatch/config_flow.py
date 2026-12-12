"""Config flow for HostWatch."""

from __future__ import annotations

import asyncio
import logging
import secrets
import uuid
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.components import webhook
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.helpers import aiohttp_client
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .const import (
    CONF_COMMAND_POLL_WEBHOOK_ID,
    CONF_COMMAND_POLL_WEBHOOK_URL,
    CONF_COMMAND_RESULT_WEBHOOK_ID,
    CONF_COMMAND_RESULT_WEBHOOK_URL,
    CONF_HA_INSTANCE_ID,
    CONF_HA_NAME,
    CONF_HA_URL,
    CONF_HA_URL_MODE,
    CONF_HEARTBEAT_WEBHOOK_ID,
    CONF_HEARTBEAT_WEBHOOK_URL,
    CONF_METRICS_WEBHOOK_ID,
    CONF_METRICS_WEBHOOK_URL,
    CONF_NODE_ID,
    CONF_NODE_NAME,
    CONF_NODE_SECRET,
    CONF_NODE_UID,
    DEFAULT_PORT,
    DOMAIN,
    PAIRING_APPROVAL_WAIT_SECONDS,
    PAIRING_ROUTE_COMPLETE,
    PAIRING_ROUTE_INFO,
    PAIRING_ROUTE_REQUEST,
)
from .storage import async_ensure_storage

_LOGGER = logging.getLogger(__name__)


class PairingError(Exception):
    """Raised when pairing fails."""


class PairingApprovalPending(PairingError):
    """Raised when the node is still waiting for local approval."""


class HostWatchConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for HostWatch."""

    VERSION = 1

    def __init__(self) -> None:
        self._pairing_info: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Start manual pairing flow from the integration UI."""
        return await self.async_step_manual(user_input)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Recover missing or inconsistent pairing credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Allow the user to start pairing recovery before setup fails."""
        return await self.async_step_reauth_confirm(user_input)

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pair with the same node again, leaving the entry in place."""
        entry = self._get_pairing_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            result = await self._async_submit_pairing(user_input, errors)
            if result is not None:
                return result
            suggested = {key: user_input[key] for key in (CONF_HOST, CONF_PORT)}
        else:
            storage = await async_ensure_storage(self.hass)
            suggested = storage.get_node(entry.data[CONF_NODE_ID]) or {}
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(_pairing_schema(), suggested),
            errors=errors,
        )

    def _get_pairing_entry(self):
        if self.source == SOURCE_REAUTH:
            return self._get_reauth_entry()
        return self._get_reconfigure_entry()

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """Handle zeroconf discovery."""
        host = discovery_info.host.rstrip(".")
        port = discovery_info.port or DEFAULT_PORT
        self._pairing_info = {
            CONF_HOST: host,
            CONF_PORT: port,
            CONF_NAME: discovery_info.name,
        }
        self.context["title_placeholders"] = {"name": discovery_info.name}
        return await self.async_step_discovered()

    async def async_step_ssdp(self, discovery_info: SsdpServiceInfo) -> ConfigFlowResult:
        """Handle SSDP discovery."""
        location = getattr(discovery_info, "ssdp_location", None) or getattr(
            discovery_info, "location", None
        )
        usn = getattr(discovery_info, "ssdp_usn", None) or getattr(
            discovery_info, "usn", None
        )
        if not location:
            return self.async_abort(reason="cannot_connect")

        try:
            parsed = urlparse(location)
            host = parsed.hostname
            port = parsed.port or DEFAULT_PORT
        except ValueError:
            return self.async_abort(reason="cannot_connect")
        if host is None:
            return self.async_abort(reason="cannot_connect")

        await self.async_set_unique_id(usn or f"{host}:{port}")
        self._abort_if_unique_id_configured()

        upnp = getattr(discovery_info, "upnp", None)
        friendly_name = None
        presentation_url = None
        if upnp and hasattr(upnp, "get"):
            friendly_name = upnp.get("friendlyName")
            presentation_url = upnp.get("presentationURL")

        pairing_port = port
        if presentation_url:
            presentation_parsed = urlparse(presentation_url)
            if presentation_parsed.hostname:
                host = presentation_parsed.hostname
            pairing_port = presentation_parsed.port or DEFAULT_PORT
        elif parsed.path == "/description.xml" and parsed.scheme == "http":
            pairing_port = DEFAULT_PORT

        self._pairing_info = {
            CONF_HOST: host,
            CONF_PORT: pairing_port,
            CONF_NAME: friendly_name or host,
        }
        self.context["title_placeholders"] = {"name": friendly_name or host}
        return await self.async_step_discovered()

    async def async_step_discovered(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm a discovered node."""
        errors: dict[str, str] = {}
        if user_input is None:
            self._pairing_info.update(
                await self._async_fetch_pairing_preview(
                    self._pairing_info[CONF_HOST], self._pairing_info[CONF_PORT]
                )
            )
        if user_input is not None:
            result = await self._async_submit_pairing(self._pairing_info | user_input, errors)
            if result is not None:
                return result

        placeholders = {
            "host": self._pairing_info.get(CONF_HOST, "unknown"),
            "port": str(self._pairing_info.get(CONF_PORT, DEFAULT_PORT)),

        }
        return self.async_show_form(
            step_id="discovered",
            description_placeholders=placeholders,
            data_schema=vol.Schema({vol.Required("pairing_code"): str}),
            errors=errors,
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pair manually with a node by host and port."""
        errors: dict[str, str] = {}
        if user_input is not None:
            result = await self._async_submit_pairing(user_input, errors)
            if result is not None:
                return result

        return self.async_show_form(
            step_id="manual",
            data_schema=_pairing_schema(),
            errors=errors,
        )

    async def _async_submit_pairing(
        self, target: dict[str, Any], errors: dict[str, str]
    ) -> ConfigFlowResult | None:
        try:
            result = await self._async_pair(target[CONF_HOST], target[CONF_PORT], target["pairing_code"].strip())
        except PairingApprovalPending:
            errors["base"] = "approval_pending"
        except PairingError as err:
            _LOGGER.warning("Pairing failed: %s", err)
            errors["base"] = "cannot_connect"
        else:
            return await self._async_save_pairing(result)
        return None

    async def _async_pair(self, host: str, port: int, code: str) -> dict[str, Any]:
        """Execute the shared pairing flow for discovery and manual setup."""
        session = aiohttp_client.async_get_clientsession(self.hass)
        try:
            fingerprint, token = code.split(".")
            if len(token) != 32 or len(fingerprint) != 64:
                raise ValueError
            ssl_context = aiohttp.Fingerprint(bytes.fromhex(fingerprint))
        except ValueError as exc:
            raise PairingError("Invalid pairing code") from exc

        base_url = f"https://{host}:{port}"
        ha_name = self.hass.config.location_name
        pairing_info: dict[str, Any]
        existing_entry = (
            self._get_pairing_entry() if self.source in (SOURCE_REAUTH, SOURCE_RECONFIGURE) else None
        )

        try:
            async with asyncio.timeout(10):
                info_response = await session.get(
                    f"{base_url}{PAIRING_ROUTE_INFO}", ssl=ssl_context, allow_redirects=False
                )
                info_response.raise_for_status()
                pairing_info = await info_response.json()
                self._pairing_info.update(
                    {
                        CONF_HOST: host,
                        CONF_PORT: port,
                        CONF_HA_URL_MODE: pairing_info.get(CONF_HA_URL_MODE, "local"),
                    }
                )
                node_uid = pairing_info.get("node_uid")
                if not isinstance(node_uid, str) or not node_uid:
                    raise PairingError("the node did not report a stable ID")
                await self.async_set_unique_id(node_uid)
                if existing_entry is not None:
                    self._abort_if_unique_id_mismatch()
                else:
                    self._abort_if_unique_id_configured()

            ha_url_mode = self._pairing_info.get(CONF_HA_URL_MODE, "local")
            use_external_url = ha_url_mode == "external"
            try:
                ha_url = get_url(
                    self.hass,
                    allow_internal=not use_external_url,
                    allow_external=use_external_url,
                    allow_ip=True,
                    prefer_external=use_external_url,
                )
            except NoURLAvailableError as err:
                raise PairingError(
                    "no matching Home Assistant URL available; configure the requested local/external URL first"
                ) from err

            heartbeat_webhook_id = uuid.uuid4().hex
            metrics_webhook_id = uuid.uuid4().hex
            command_result_webhook_id = uuid.uuid4().hex
            command_poll_webhook_id = uuid.uuid4().hex
            request_payload = {
                CONF_HA_NAME: ha_name,
                CONF_HA_URL: ha_url,
                CONF_HA_INSTANCE_ID: DOMAIN,
                "pairing_code": code,
            }

            async with asyncio.timeout(10):
                request_response = await session.post(
                    f"{base_url}{PAIRING_ROUTE_REQUEST}",
                    json=request_payload,
                    allow_redirects=False,
                    ssl=ssl_context,
                )
                request_response.raise_for_status()
                request_result = await request_response.json()

            complete_payload = {
                CONF_NODE_ID: existing_entry.data[CONF_NODE_ID] if existing_entry else str(uuid.uuid4()),
                CONF_NODE_SECRET: secrets.token_hex(32),
                CONF_HA_NAME: ha_name,
                CONF_HA_URL: ha_url,
                CONF_HEARTBEAT_WEBHOOK_URL: f"{ha_url}{webhook.async_generate_path(heartbeat_webhook_id)}",
                CONF_METRICS_WEBHOOK_URL: f"{ha_url}{webhook.async_generate_path(metrics_webhook_id)}",
                CONF_COMMAND_RESULT_WEBHOOK_URL: f"{ha_url}{webhook.async_generate_path(command_result_webhook_id)}",
                CONF_COMMAND_POLL_WEBHOOK_URL: f"{ha_url}{webhook.async_generate_path(command_poll_webhook_id)}",
                "request_id": request_result["request_id"],
            }
            async with asyncio.timeout(PAIRING_APPROVAL_WAIT_SECONDS + 10):
                complete_result = await self._async_complete_pairing(
                    session=session,
                    base_url=base_url,
                    payload=complete_payload,
                    ssl_context=ssl_context,
                )
        except TimeoutError as err:
            raise PairingError(
                f"timed out while waiting for node approval after {PAIRING_APPROVAL_WAIT_SECONDS} seconds"
            ) from err
        except (aiohttp.ClientError, KeyError, ValueError) as err:
            raise PairingError(str(err)) from err

        return {
            CONF_HOST: host,
            CONF_PORT: port,
            CONF_NODE_ID: complete_payload[CONF_NODE_ID],
            CONF_NODE_UID: node_uid,
            CONF_NODE_NAME: pairing_info.get("node_name", host),
            CONF_NODE_SECRET: complete_payload[CONF_NODE_SECRET],
            CONF_HEARTBEAT_WEBHOOK_ID: heartbeat_webhook_id,
            CONF_METRICS_WEBHOOK_ID: metrics_webhook_id,
            CONF_COMMAND_RESULT_WEBHOOK_ID: command_result_webhook_id,
            CONF_COMMAND_POLL_WEBHOOK_ID: command_poll_webhook_id,
            "capabilities": complete_result.get("capabilities", {}),
            "platform": complete_result.get("platform", {}),
        }

    async def _async_complete_pairing(
        self,
        *,
        session: aiohttp.ClientSession,
        base_url: str,
        payload: dict[str, Any],
        ssl_context: aiohttp.Fingerprint,
    ) -> dict[str, Any]:
        """Wait briefly for local approval, then complete pairing."""
        for _attempt in range(PAIRING_APPROVAL_WAIT_SECONDS):
            try:
                complete_response = await session.post(
                    f"{base_url}{PAIRING_ROUTE_COMPLETE}",
                    json=payload,
                    allow_redirects=False,
                    ssl=ssl_context,
                )
                complete_response.raise_for_status()
                return await complete_response.json()
            except aiohttp.ClientResponseError as err:
                if err.status != 409:
                    raise
                await asyncio.sleep(1)

        raise PairingApprovalPending("the node is still waiting for local approval")

    async def _async_fetch_pairing_preview(self, host: str, port: int) -> dict[str, Any]:
        """Fetch minimal pairing preview data for the discovery dialog."""
        session = aiohttp_client.async_get_clientsession(self.hass)
        # Discovery preview is untrusted; never send credentials on this connection.
        base_url = f"https://{host}:{port}"
        try:
            async with asyncio.timeout(10):
                response = await session.get(f"{base_url}{PAIRING_ROUTE_INFO}", ssl=False, allow_redirects=False)
                response.raise_for_status()
                payload = await response.json()
        except (TimeoutError, aiohttp.ClientError, ValueError):
            return {}

        node_uid = payload.get("node_uid")
        if node_uid:
            await self.async_set_unique_id(node_uid)
            self._abort_if_unique_id_configured()
        return {

            "node_uid": node_uid,
            CONF_HA_URL_MODE: payload.get(CONF_HA_URL_MODE, "local"),
        }

    async def _async_save_pairing(self, result: dict[str, Any]) -> ConfigFlowResult:
        """Persist approved pairing metadata for a new or existing entry."""
        data = {
            key: result[key]
            for key in (
                CONF_NODE_ID,
                CONF_NODE_UID,
                CONF_NODE_NAME,
                CONF_NODE_SECRET,
                CONF_HEARTBEAT_WEBHOOK_ID,
                CONF_METRICS_WEBHOOK_ID,
                CONF_COMMAND_RESULT_WEBHOOK_ID,
                CONF_COMMAND_POLL_WEBHOOK_ID,
            )
        }
        storage = await async_ensure_storage(self.hass)
        existing = storage.get_node(result[CONF_NODE_ID]) or {}
        await storage.async_upsert_node(
            {
                "metrics": {},
                **existing,
                **data,
                "secure_transport": True,
                "pending_commands": [],
                "maintenance": {},
                "host": result[CONF_HOST],
                "port": result[CONF_PORT],
                "capabilities": result["capabilities"],
                "platform": result["platform"],
                "online": False,
            }
        )
        if self.source in (SOURCE_REAUTH, SOURCE_RECONFIGURE):
            return self.async_update_reload_and_abort(self._get_pairing_entry(), data_updates=data)
        return self.async_create_entry(
            title=result[CONF_NODE_NAME],
            data=data,
        )


def _pairing_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST): str,
            vol.Required("pairing_code"): str,
            vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                int, vol.Range(min=1, max=65535)
            ),
        }
    )
