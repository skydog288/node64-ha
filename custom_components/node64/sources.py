"""Zuordnung uid -> Datenquelle: Ist der Wert einer Entität noch verlässlich?

Fällt ein Endpunkt weg (Modul aus) oder schlägt er mehrmals hintereinander fehl,
sind die zugehörigen Entitäten "nicht verfügbar" – statt 0, "aus" oder einem
beliebig alten Wert anzuzeigen.
"""

from __future__ import annotations

from .cleanup import parse_dynamic
from .const import DETAIL_ERROR
from .descriptions import BINARY_SENSORS, SENSORS
from .guests import DATASET as GUESTS
from .interfaces import DATASET as IFACES
from .storage import DATASET as STORAGE
from .tiles import DATASET as TILES
from .vpn64 import STATUS as VPN_STATUS, UPLINK as VPN_UPLINK

# Datensätze aus den Host-Details; die Objekt-id beginnt mit "<host-uid>/"
HOST_DETAIL_SETS = {GUESTS, IFACES, STORAGE, TILES}

# Feste uids außerhalb von descriptions.py; nicht genannte ("version", "reachable", "refresh")
# hängen an keinem einzelnen Endpunkt
FIXED_SOURCES = {
    "checks_total": "checks",
    "checks_down": "checks",
    "checks_up": "checks",
    "any_check_down": "checks",
    "monitor_problems": "monitor_problems",
    "monitor_any_problem": "monitor_problems",
    "monitor_hosts": "monitor_hosts",
    "proxy_hosts": "cdn64_hosts",
    "honeypot_events_24h": "honeypot_stats",
    "honeypot_exploits_24h": "honeypot_stats",
    "vpn64_ready": VPN_STATUS,
    "vpn64_problem": VPN_STATUS,
    "vpn64_connected": VPN_STATUS,
    "vpn64_devices": VPN_STATUS,
    "vpn64_uplink": VPN_UPLINK,
}

_STATIC_SOURCES: dict[str, str] = {
    **FIXED_SOURCES,
    **{d.uid: "metrics" if d.metric else d.source or "" for d in SENSORS},
    **{d.uid: d.source for d in BINARY_SENSORS},
}


def sources_for(uid: str) -> tuple[str, ...]:
    """Datenquellen einer uid (ohne Config-Entry-Präfix); leer = an keinen Endpunkt gebunden."""
    if source := _STATIC_SOURCES.get(uid):
        return (source,)
    if (parsed := parse_dynamic(uid)) is None:
        return ()
    family, obj_id = parsed
    if family.dataset in HOST_DETAIL_SETS:
        return ("monitor_hosts", f"{DETAIL_ERROR}:{obj_id.partition('/')[0]}")
    return (family.dataset,)
