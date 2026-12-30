"""VPN-Karte (custom:node64-vpn-card): Aufbau der VPN64-Verbindungen für das Dashboard.

Der WebSocket-Befehl ``node64/vpn`` liefert, was die Karte zeichnet: VPN-Server mit ihren
Geräten, Client-Verbindungen (Site-to-Site), die Netze, die erreichbar sind (Heimnetz,
Netze hinter Geräten und Gegenstellen, Internet) und zu jedem Teil die entity_ids, damit die
Karte die Details der Entität öffnen kann. Daten kommen aus dem letzten Abruf der
Integration, die Node wird dafür nicht extra gefragt.

Er liest nur; je nach Node-Option ist der Zugriff auf Administratoren beschränkt
(wie ``node64/honeypot``). Schlüssel,
Gegenstellen-Adressen (``endpoint``) und die Geräte-Konfiguration gibt er nie heraus.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN
from .helpers import as_list
from .security import card_allowed
from .vpn64 import CLI, CLIENTS, DEV, SRV, STATUS, UPLINK, clients, servers

if TYPE_CHECKING:
    from .coordinator import Node64Coordinator

WS_VPN = "node64/vpn"
ROUTING = "vpn64_routing"

# Entitäten je Teil: Schlüssel in der Antwort -> (Plattform, Endung der uid)
SERVER_ENTITIES = {"running": ("binary_sensor", "_running"), "connected": ("sensor", "_connected"),
                   "switch": ("switch", "_switch")}
DEVICE_ENTITIES = {"connected": ("binary_sensor", "_connected"), "rx": ("sensor", "_rx"), "tx": ("sensor", "_tx"),
                   "handshake": ("sensor", "_handshake"), "switch": ("switch", "_switch"),
                   "access": ("select", "_access")}
CLIENT_ENTITIES = {"connected": ("binary_sensor", "_connected"), "rx": ("sensor", "_rx"), "tx": ("sensor", "_tx"),
                   "switch": ("switch", "_switch")}


def routes(data: dict | None) -> list[dict]:
    """Routing-Tabelle der Node (``/api/vpn64/routing``, fehlt bei älteren Versionen)."""
    return [r for r in as_list((data or {}).get(ROUTING), "routes") if isinstance(r, dict) and r.get("network")]


def home_nets(data: dict | None) -> list[str]:
    nets = [str(r["network"]) for r in routes(data) if r.get("kind") == "home"]
    if not nets:  # ältere Node ohne Routing-Tabelle
        nets = status_home_nets(data)
    return nets


def status_home_nets(data: dict | None) -> list[str]:
    status = (data or {}).get(STATUS)
    nets = status.get("home_nets") if isinstance(status, dict) else None
    return [str(n) for n in nets if isinstance(n, str)] if isinstance(nets, list) else []


def device_networks(data: dict | None, uid: str) -> list[str]:
    """Netze hinter einem VPN-Gerät (z. B. das LAN am Zweitstandort), aus der Routing-Tabelle."""
    return [str(r["network"]) for r in routes(data) if r.get("kind") == "device" and str(r.get("device")) == uid]


def _num(v: Any) -> int | float | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _entities(reg: er.EntityRegistry, entry_id: str, base: str, kinds: dict[str, tuple[str, str]]) -> dict[str, str]:
    out = {}
    for key, (platform, suffix) in kinds.items():
        if ent := reg.async_get_entity_id(platform, DOMAIN, f"{entry_id}_{base}{suffix}"):
            out[key] = ent
    return out


def _device_id(reg: er.EntityRegistry, entities: dict[str, str]) -> str | None:
    for ent in entities.values():
        if (e := reg.async_get(ent)) and e.device_id:
            return e.device_id
    return None


def topology(hass: HomeAssistant, coord: Node64Coordinator) -> dict[str, Any]:
    """Alles, was die VPN-Karte zeichnet; ``supported`` False, wenn VPN64 aus oder die Node zu alt ist."""
    data = coord.data or {}
    status = data.get(STATUS)
    reg = er.async_get(hass)
    eid = coord.entry.entry_id
    node = (data.get("status") or {}).get("node") if isinstance(data.get("status"), dict) else None
    supported = isinstance(status, dict) and status.get("supported") is not False
    timestamps = data.get("_vpn_updated") or {}
    updated = min(timestamps.values()) if STATUS in timestamps else None
    max_age = max(90, 2 * coord.entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL) + 30)
    age = max(0, dt_util.utcnow().timestamp() - updated) if updated is not None else None
    failed = sorted(name for name in (STATUS, CLIENTS, UPLINK, ROUTING) if name in coord.errors)
    if not supported:
        freshness = "unavailable" if not coord.last_update_success or STATUS in failed else "unsupported"
    elif not coord.last_update_success or failed or age is None or age > max_age:
        freshness = "stale"
    else:
        freshness = "fresh"
    out: dict[str, Any] = {
        "supported": supported,
        "freshness": freshness,
        "updated": updated,
        "source_updated": timestamps,
        "age_seconds": age,
        "max_age_seconds": max_age,
        "stale_sources": failed,
        "node": {
            "name": (node or {}).get("name") if isinstance(node, dict) else None,
            "host": urlparse(coord.api.base_url).hostname,
            "title": coord.entry.title,
        },
        "home_nets": home_nets(data),
        "servers": [],
        "clients": [],
        "uplink": None,
    }
    if not out["supported"]:
        return out

    for srv in servers(data):
        if not (sid := srv.get("uid")):
            continue
        sid = str(sid)
        ents = _entities(reg, eid, f"{SRV}{sid}", SERVER_ENTITIES)
        devs = []
        for dev in as_list(srv.get("devices")):
            if not (uid := dev.get("uid")):
                continue
            uid = str(uid)
            dents = _entities(reg, eid, f"{DEV}{uid}", DEVICE_ENTITIES)
            devs.append({
                "uid": uid,
                "name": dev.get("name") or uid,
                "address4": dev.get("address4"),
                "access": dev.get("access"),
                "way": dev.get("way"),
                "enabled": dev.get("enabled"),
                "expired": dev.get("expired"),
                "connected": dev.get("connected") is True,
                "rx_bytes": _num(dev.get("rx_bytes")),
                "tx_bytes": _num(dev.get("tx_bytes")),
                "last_handshake": dev.get("last_handshake") or None,
                "networks": device_networks(data, uid),
                "entities": dents,
                "device_id": _device_id(reg, dents),
            })
        out["servers"].append({
            "uid": sid,
            "name": srv.get("name") or sid,
            "net4": srv.get("net4"),
            "net6": srv.get("net6"),
            "port": _num(srv.get("port")),
            "enabled": srv.get("enabled"),
            "running": srv.get("running") is True,
            "connected": _num(srv.get("connected")),
            "devices": devs,
            "entities": ents,
            "device_id": _device_id(reg, ents),
        })

    for cli in clients(data):
        if not (cid := cli.get("uid")):
            continue
        cid = str(cid)
        cents = _entities(reg, eid, f"{CLI}{cid}", CLIENT_ENTITIES)
        out["clients"].append({
            "uid": cid,
            "name": cli.get("name") or cid,
            "enabled": cli.get("enabled"),
            "connected": cli.get("connected") is True,
            "rx_bytes": _num(cli.get("rx_bytes")),
            "tx_bytes": _num(cli.get("tx_bytes")),
            "networks": [
                {"network": str(n.get("network")), "state": n.get("state")}
                for n in as_list(cli.get("networks")) if isinstance(n, dict) and n.get("network")
            ],
            "entities": cents,
            "device_id": _device_id(reg, cents),
        })

    up = data.get(UPLINK)
    if isinstance(up, dict) and up.get("configured"):
        ent = reg.async_get_entity_id("binary_sensor", DOMAIN, f"{eid}_vpn64_uplink")
        out["uplink"] = {"connected": up.get("connected") is True, "running": up.get("running") is True,
                         "entity": ent}
    return out


@websocket_api.websocket_command({vol.Required("type"): WS_VPN, vol.Optional("config_entry_id"): str})
@websocket_api.async_response
async def ws_vpn(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Aufbau der VPN64-Verbindungen einer Node."""
    from .services import pick_coordinator  # spät: services -> coordinator

    try:
        coord = pick_coordinator(hass, msg.get("config_entry_id"))
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "node_not_found", err.translation_key or str(err))
        return
    if card_allowed(coord, connection, msg["id"]):
        connection.send_result(msg["id"], topology(hass, coord))
