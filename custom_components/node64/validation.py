"""Strukturprüfung der abgefragten Node64-Endpunkte.

Unbekannte zusätzliche Felder sind erlaubt. Eine Fehlerseite oder ein falscher
Datentyp darf nicht als erfolgreiche, leere Liste (Entwarnung) gelten.
"""
from __future__ import annotations

from typing import Any

from .api import Node64ResponseError

_LISTS = {
    "modules": "modules",
    "checks": "checks",
    "monitor_hosts": "hosts",
    "monitor_problems": "problems",
    "certs": "certs",
    "cdn64_hosts": "hosts",
    "vpn64_clients": "clients",
    "vpn64_routing": "routes",
}

# Nur bekannte Felder prüfen, zusätzliche Felder neuer Node-Versionen bleiben erlaubt.
_NUMBER = (int, float)
_OBJECTS = {
    "monitor_overview": {"counts": dict, "unreachable": _NUMBER, "services": _NUMBER,
                         "open_unacked": _NUMBER, "running": bool},
    "dns64_status": {"blocking": dict, "listen": str, "retentionDays": _NUMBER, "router": str, "version": str},
    "dns64_summary": {"summary": dict, "cache": dict, "blocklistSize": _NUMBER,
                      "uptimeSeconds": _NUMBER, "version": str},
    "dyndns_status": {"ipv4": dict, "ipv6": dict, "limit": dict, "interval_minutes": _NUMBER},
    "cdn64_stats": {"decoy_active": bool, "dropped": _NUMBER, "hours": _NUMBER},
    "honeypot_stats": {"events": _NUMBER, "sources": _NUMBER, "logins": _NUMBER, "by_kind": list, "by_country": list},
    "vpn64_status": {"supported": bool, "ready": bool, "endpoint": str, "home_nets": list,
                     "checks": (list, dict), "servers": (list, dict)},
    "vpn64_uplink": {"configured": bool, "connected": bool, "running": bool, "lost": bool, "endpoint": str},
}


def _objects(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, dict) and bool(item) for item in value)


def _collection(value: Any, key: str) -> bool:
    if _objects(value):
        return all(not ({"error", "errors"} & item.keys()) or len(item) > 1 for item in value)
    if not isinstance(value, dict):
        return False
    for name in (key, "items", "data", "results", "list"):
        if name in value:
            return _objects(value[name])
    # Kompatibilität mit per ID indizierten Objektlisten, aber keine Fehler-Envelopes.
    reserved = {"error", "errors", "message", "status", "counts", "success", "ok"}
    return bool(value) and not (reserved & value.keys()) and all(
        isinstance(item, dict) and bool(item) for item in value.values()
    )


def validate_response(source: str, value: Any) -> Any:
    """Bekannte Datenquellen prüfen und unverändert zurückgeben."""
    valid = True
    if source == "status":
        # Alte Nodes liefern eventuell keine ID, aber ein echtes node-Objekt.
        node = value.get("node") if isinstance(value, dict) else None
        valid = isinstance(node, dict) and any(
            isinstance(node.get(key), str) and node[key].strip() for key in ("id", "name", "version")
        )
    elif source == "version":
        valid = (isinstance(value, str) and bool(value.strip()) and not value.lstrip().startswith("<")) or (
            isinstance(value, dict) and isinstance(value.get("version"), str) and bool(value["version"].strip())
        )
    elif source in _LISTS:
        key = _LISTS[source]
        valid = _collection(value, key)
        if valid and source == "checks":
            items = value if isinstance(value, list) else next(
                (value[k] for k in (key, "items", "data", "results", "list") if k in value), None
            )
            if items is not None:
                valid = all(
                    any(isinstance(item.get(k), (str, int)) and bool(item[k])
                        for k in ("token", "id", "uid", "_key", "slug", "name", "hostname", "host", "domain"))
                    for item in items
                )
    elif source == "monitor_guests":
        valid = isinstance(value, dict) and "services" in value and _collection(value["services"], "services")
    elif source in _OBJECTS:
        fields = _OBJECTS[source]
        present = {key: value[key] for key in fields if key in value and value[key] is not None} if isinstance(
            value, dict
        ) else {}
        valid = bool(present) and all(isinstance(item, fields[key]) for key, item in present.items())
        if valid and source == "vpn64_status" and "servers" in value:
            valid = _collection(value["servers"], "servers")
    elif source == "metrics":
        valid = isinstance(value, str) and bool(value.strip()) and not value.lstrip().startswith("<")
    if not valid:
        # Keine Rohdaten: sie können Tokens, URLs und Nachrichten enthalten.
        raise Node64ResponseError(f"Ungültige Antwortstruktur ({source})")
    return value
