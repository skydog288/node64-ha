"""Aktionen (Services) der Node64-Integration.

Werden einmal beim Start von Home Assistant registriert (nicht je Config-Entry).
``api_call`` ist nur für Admins und Automationen nutzbar; schreibende Methoden
müssen in den Optionen der jeweiligen Node freigeschaltet sein. Der Nur-Lesen-Modus
hat Vorrang und sperrt auch die übrigen schreibenden Aktionen.
"""

from __future__ import annotations

import posixpath
from typing import Any
from urllib.parse import unquote, urlsplit

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service
import voluptuous as vol

from .api import Node64Error
from .const import (
    CONF_ALLOW_WRITE,
    DOMAIN,
    SERVICE_API_CALL,
    SERVICE_DNS64_PAUSE,
    SERVICE_DNS64_RESUME,
)
from .coordinator import Node64Coordinator
from .helpers import api_error
from .security import ensure_write_allowed, known_read_path

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
READ_METHODS = {"GET"}
WRITE_METHODS = {"POST", "PUT", "DELETE"}

TARGET_SCHEMA = {
    vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
}


def get_coordinator(hass: HomeAssistant, call: ServiceCall) -> Node64Coordinator:
    """Die gewünschte Node einer Aktion: per config_entry_id oder die einzige geladene."""
    return pick_coordinator(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))


def pick_coordinator(hass: HomeAssistant, entry_id: str | None) -> Node64Coordinator:
    """Node per config_entry_id oder die einzige geladene (auch für die WebSocket-Befehle)."""
    loaded = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
    if entry_id:
        for e in loaded:
            if e.entry_id == entry_id:
                return e.runtime_data
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_loaded",
            translation_placeholders={"entry_id": entry_id},
        )
    if not loaded:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_node_loaded")
    if len(loaded) > 1:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="multiple_nodes")
    return loaded[0].runtime_data


def clean_path(path: str) -> str:
    """Pfad prüfen und normalisieren: nur /api/…, keine Umwege über ../ oder andere Hosts."""
    if any(ord(c) < 32 or ord(c) == 127 for c in path):
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="path_not_relative")
    try:
        parts = urlsplit(path)
    except ValueError as err:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="path_not_relative") from err
    # Kodierte Zeichen (%2e%2e = "..") auflösen: aiohttp/yarl tut es beim Senden auch
    decoded = unquote(parts.path)
    if (parts.scheme or parts.netloc or parts.fragment or "\\" in decoded
            or "%" in decoded or any(ord(c) < 32 or ord(c) == 127 for c in decoded)):
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="path_not_relative")
    if ".." in decoded.split("/"):
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="path_dotdot")
    norm = posixpath.normpath(decoded)
    if not norm.startswith("/api/"):
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="path_not_api")
    return norm + (f"?{parts.query}" if parts.query else "")


async def _api_call(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    coord = get_coordinator(hass, call)
    method: str = call.data["method"]
    path = clean_path(call.data["path"])
    if method in WRITE_METHODS or not known_read_path(path):
        ensure_write_allowed(coord)
    if method in WRITE_METHODS and not coord.entry.options.get(CONF_ALLOW_WRITE, False):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="write_blocked",
            translation_placeholders={"method": method},
        )
    try:
        result = await coord.api.request(method, path, json=call.data.get("body") or None)
    except Node64Error as err:
        raise api_error(err) from err
    if method in WRITE_METHODS:
        await coord.async_request_refresh()
    return {"data": result}


async def _dns64_pause(hass: HomeAssistant, call: ServiceCall) -> None:
    coord = get_coordinator(hass, call)
    ensure_write_allowed(coord)
    minutes = call.data["minutes"]
    try:
        await coord.api.post("/api/dns64/pause", {"minutes": minutes, "seconds": minutes * 60})
    except Node64Error as err:
        raise api_error(err) from err
    await coord.async_request_refresh()


async def _dns64_resume(hass: HomeAssistant, call: ServiceCall) -> None:
    coord = get_coordinator(hass, call)
    ensure_write_allowed(coord)
    try:
        await coord.api.request("DELETE", "/api/dns64/pause")
    except Node64Error as err:
        raise api_error(err) from err
    await coord.async_request_refresh()


def async_setup_services(hass: HomeAssistant) -> None:
    async def api_call(call: ServiceCall) -> dict[str, Any]:
        return await _api_call(hass, call)

    async def dns64_pause(call: ServiceCall) -> None:
        await _dns64_pause(hass, call)

    async def dns64_resume(call: ServiceCall) -> None:
        await _dns64_resume(hass, call)

    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_API_CALL,
        api_call,
        schema=vol.Schema(
            {
                vol.Required("method"): vol.In(sorted(READ_METHODS | WRITE_METHODS)),
                vol.Required("path"): cv.string,
                vol.Optional("body"): dict,
                **TARGET_SCHEMA,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DNS64_PAUSE,
        dns64_pause,
        schema=vol.Schema({vol.Required("minutes"): vol.All(int, vol.Range(min=1, max=1440)), **TARGET_SCHEMA}),
    )
    hass.services.async_register(DOMAIN, SERVICE_DNS64_RESUME, dns64_resume, schema=vol.Schema(TARGET_SCHEMA))
