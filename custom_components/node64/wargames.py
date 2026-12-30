"""Dashboard-Karten: WARgames (Honeypot-Angriffe als Weltkarte), Host-Karte und VPN-Karte.

* Die Integration liefert die Karte selbst aus (``/node64_static/…``) und meldet sie
  beim Frontend an – Nutzer müssen keine Ressource anlegen. Schrift (VT323) und
  Weltkarte (world-atlas) liegen bei, die Karte lädt nichts aus dem Internet.
* Der WebSocket-Befehl ``node64/honeypot`` liefert Ereignisse und Status des Honeypots.
  Er liest nur und ist je nach Node-Option auf Administratoren beschränkt;
  für Wandtablets kann der Zugriff für angemeldete Benutzer erlaubt werden.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.loader import async_get_integration
import voluptuous as vol

from .api import Node64AuthError, Node64Error, Node64NotFound
from .const import DOMAIN
from .helpers import as_list
from .security import card_allowed

_LOGGER = logging.getLogger(__name__)

URL_BASE = "/node64_static"
FRONTEND_DIR = Path(__file__).parent / "frontend"
CARD_FILE = "node64-wargames.js"
HOST_CARD_FILE = "node64-host-card.js"  # custom:node64-host-card, siehe frontend/
VPN_CARD_FILE = "node64-vpn-card.js"  # custom:node64-vpn-card, Daten aus vpnmap.py
WS_HONEYPOT = "node64/honeypot"
DEFAULT_LIMIT = 400
MAX_LIMIT = 1000
EVENTS_PATH = "/api/honeypot/events?limit={limit}"
STATUS_PATH = "/api/honeypot/status"


async def async_setup_frontend(hass: HomeAssistant) -> None:
    """Dateien der Karten ausliefern und die Module beim Frontend anmelden."""
    if hass.http is None:  # ohne HTTP (z. B. in Tests) gibt es nichts auszuliefern
        return
    await hass.http.async_register_static_paths([StaticPathConfig(URL_BASE, str(FRONTEND_DIR), True)])
    from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, add_extra_js_url

    if DATA_EXTRA_MODULE_URL not in hass.data:
        _LOGGER.debug("Node64: Frontend nicht geladen, WARgames-Karte wird nicht angemeldet")
        return
    version = (await async_get_integration(hass, DOMAIN)).version
    for name in (CARD_FILE, HOST_CARD_FILE, VPN_CARD_FILE):
        add_extra_js_url(hass, f"{URL_BASE}/{name}?v={version}")


@callback
def async_setup_websocket(hass: HomeAssistant) -> None:
    from .vpnmap import ws_vpn

    websocket_api.async_register_command(hass, ws_honeypot)
    websocket_api.async_register_command(hass, ws_vpn)


# Never forward unrestricted API objects to dashboard clients.
_EVENT_FIELDS = {"time", "src", "country", "kind", "path", "src_port", "source", "service", "sni", "host", "user_agent"}


def _safe_event(event: dict) -> dict:
    result = {k: v[:1024] for k, v in event.items() if k in _EVENT_FIELDS and isinstance(v, str)}
    if type(event.get("src_port")) is int:
        result["src_port"] = event["src_port"]
    if "path" in result and isinstance(result["path"], str):
        result["path"] = result["path"].split("?", 1)[0].split("#", 1)[0]
    return result


def _safe_status(status: Any) -> dict | None:
    if not isinstance(status, dict):
        return None
    result = {"running": status["running"]} if isinstance(status.get("running"), bool) else {}
    if isinstance(report := status.get("report"), dict):
        result["report"] = {k: report[k] for k in ("sources_today", "sources_total") if type(report.get(k)) is int}
    return result


def _error_code(err: Exception) -> str:
    if isinstance(err, Node64NotFound):
        return "not_found"  # Honeypot-Modul aus oder Node zu alt
    if isinstance(err, Node64AuthError):
        return "invalid_auth"
    return "cannot_connect"


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_HONEYPOT,
        vol.Optional("limit", default=DEFAULT_LIMIT): vol.All(int, vol.Range(min=1, max=MAX_LIMIT)),
        vol.Optional("config_entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_honeypot(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Letzte Ereignisse und Status des Honeypots einer Node."""
    from .services import pick_coordinator  # spät: services -> coordinator

    try:
        coord = pick_coordinator(hass, msg.get("config_entry_id"))
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "node_not_found", err.translation_key or str(err))
        return
    if not card_allowed(coord, connection, msg["id"]):
        return
    events, status = await asyncio.gather(
        coord.api.get(EVENTS_PATH.format(limit=msg["limit"])),
        coord.api.get(STATUS_PATH),
        return_exceptions=True,
    )
    if isinstance(events, BaseException):
        if not isinstance(events, Node64Error):
            raise events
        connection.send_error(msg["id"], _error_code(events), str(events))
        return
    connection.send_result(
        msg["id"],
        {
            "events": [_safe_event(e) for e in as_list(events, "events")][:msg["limit"]],
            "status": _safe_status(status),
        },
    )
