"""Sensoren: feste Liste (descriptions.py) plus je Check, Host und Zertifikat."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import Node64Coordinator
from .descriptions import HOST_VALUES, SENSORS, SensorDesc
from .entity import N64Sensor, Node64Entity, setup_discovery
from .guests import build_guest_sensors
from .helpers import (
    EXPIRY_KEYS,
    as_list,
    days_left,
    find,
    first,
    get_path,
    ident,
    label,
    parse_dt,
    state_ok,
    state_text,
    unix_dt,
)
from .interfaces import build_iface_sensors
from .storage import build_svc_sensors
from .tiles import DISK, build_tile_sensors

LATENCY_KEYS = ("last_latency_ms", "last_ms", "latency_ms", "response_ms", "duration_ms", "rtt_ms", "response_time_ms")
CERT_ATTRS = ("names", "issuer", "not_before", "not_after", "status", "source", "auto_renew", "used_by")


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    setup_discovery(entry, async_add_entities, _build)


def _value(desc: SensorDesc):
    """Lese-Funktion für einen Eintrag der festen Liste."""
    if desc.metric:
        key = f"{desc.metric}|"

        def read(data: dict) -> Any:
            v = (data.get("metrics_idx") or {}).get(key)
            if desc.timestamp:
                return unix_dt(v)
            if isinstance(v, float) and v.is_integer() and desc.device_class is None:
                return int(v)  # Zähler ohne ".0"
            return v

        return read

    def read_json(data: dict) -> Any:
        v = get_path(data.get(desc.source), desc.path)
        if desc.timestamp:
            return parse_dt(v)
        if isinstance(v, (dict, list)):
            return None
        return v

    return read_json


def _has_source(c: Node64Coordinator, desc: SensorDesc) -> bool:
    d = c.data
    if desc.metric:
        return f"{desc.metric}|" in (d.get("metrics_idx") or {})
    return isinstance(d.get(desc.source), dict)


def check_value(item: dict | None, *keys: str) -> Any:
    """Wert aus einem Healthcheck, auch aus dem verschachtelten ``state``."""
    if not item:
        return None
    nested = item.get("state") if isinstance(item.get("state"), dict) else {}
    for k in keys:
        for src in (item, nested):
            v = src.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return v
    return None


def host_device_names(hosts: list[dict]) -> dict[str, str]:
    """Gerätename je Host-uid; doppelte Namen bekommen die Art angehängt."""
    names = [label(h) for h in hosts]
    out: dict[str, str] = {}
    for host, name in zip(hosts, names, strict=True):
        hid = ident(host)
        if not hid:
            continue
        if names.count(name) > 1 and host.get("kind"):
            name = f"{name} ({host['kind']})"
        out[hid] = f"Monitor64 {name}"
    return out


def _meter(host: dict | None, meter: str) -> float | None:
    for m in (host or {}).get("meters") or []:
        if isinstance(m, dict) and m.get("label") == meter and isinstance(m.get("value"), (int, float)):
            return m["value"]
    return None


def host_disk(data: dict, hid: str) -> float | None:
    """Datenträger in %: Balken der Host-Liste, sonst aus den Host-Details (Hosts mit Kachelwerten)."""
    host = find(data, "monitor_hosts", hid, "hosts")
    if (v := _meter(host, "disk")) is not None:
        return v
    v = ((data.get(DISK) or {}).get(hid))
    return v if isinstance(v, (int, float)) else None


def _build(c: Node64Coordinator) -> Iterable[Node64Entity]:
    d = c.data

    # --- Node ---------------------------------------------------------
    yield N64Sensor(
        c, "version", "version", "node", lambda _d: c.node_version(), icon="mdi:tag", category=EntityCategory.DIAGNOSTIC
    )

    # --- Feste Liste --------------------------------------------------
    for desc in SENSORS:
        if not _has_source(c, desc):
            continue
        yield N64Sensor(
            c,
            desc.uid,
            desc.key,
            desc.group,
            _value(desc),
            unit=desc.unit,
            device_class=desc.device_class,
            state_class=desc.state_class,
            enabled=desc.enabled,
            icon=desc.icon,
            category=desc.category,
            suggested_unit=desc.suggested_unit,
            precision=desc.precision,
        )

    # --- Healthchecks -------------------------------------------------
    checks = as_list(d.get("checks"), "checks")
    if d.get("checks") is not None:
        yield N64Sensor(
            c, "checks_total", "checks_total", "healthchecks",
            lambda data: len(as_list(data.get("checks"), "checks")),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:heart-pulse",
        )
        yield N64Sensor(
            c, "checks_down", "checks_down", "healthchecks",
            lambda data: sum(1 for x in as_list(data.get("checks"), "checks") if state_ok(x) is False),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:alert-circle",
        )
        yield N64Sensor(
            c, "checks_up", "checks_up", "healthchecks",
            lambda data: sum(1 for x in as_list(data.get("checks"), "checks") if state_ok(x) is True),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:check-circle",
        )
    for item in checks:
        cid = ident(item)
        if not cid or check_value(item, *LATENCY_KEYS) is None:
            continue
        yield N64Sensor(
            c, f"check_{cid}_latency", ("check_latency", label(item)), "healthchecks",
            lambda data, cid=cid: check_value(find(data, "checks", cid, "checks"), *LATENCY_KEYS),
            unit=UnitOfTime.MILLISECONDS, device_class=SensorDeviceClass.DURATION,
            state_class=SensorStateClass.MEASUREMENT, precision=1,
        )

    # --- Monitor64 ----------------------------------------------------
    if d.get("monitor_problems") is not None:
        yield N64Sensor(
            c, "monitor_problems", "monitor_problems", "monitor64",
            lambda data: len(as_list(data.get("monitor_problems"), "problems")),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:alert",
        )
    hosts = as_list(d.get("monitor_hosts"), "hosts")
    if d.get("monitor_hosts") is not None:
        yield N64Sensor(
            c, "monitor_hosts", "monitor_hosts", "monitor64",
            lambda data: len(as_list(data.get("monitor_hosts"), "hosts")),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:server",
        )
    dev_names = host_device_names(hosts)
    for host in hosts:
        hid = ident(host)
        if not hid:
            continue
        dev = {"sub": hid, "sub_name": dev_names[hid]}

        def _host(data: dict, hid: str = hid) -> dict | None:
            return find(data, "monitor_hosts", hid, "hosts")

        yield N64Sensor(
            c, f"host_{hid}_state", "host_state", "monitor64",
            lambda data, h=_host: state_text(h(data) or {}),
            attrs_fn=lambda data, h=_host: _host_attrs(h(data)),
            icon="mdi:server", **dev,
        )
        for path, (unit, enabled) in HOST_VALUES.items():
            if not isinstance(host.get(path), (int, float)) or isinstance(host.get(path), bool):
                continue
            yield N64Sensor(
                c, f"host_{hid}_{path}", f"host_{path}", "monitor64",
                lambda data, h=_host, p=path: (h(data) or {}).get(p),
                unit=unit, state_class=SensorStateClass.MEASUREMENT, enabled=enabled,
                precision=1 if unit == PERCENTAGE else None, **dev,
            )
        if host_disk(d, hid) is not None:
            yield N64Sensor(
                c, f"host_{hid}_disk", "host_disk", "monitor64",
                lambda data, hid=hid: host_disk(data, hid),
                unit=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT, precision=1,
                icon="mdi:harddisk", **dev,
            )
    yield from build_iface_sensors(c, dev_names)
    yield from build_tile_sensors(c, dev_names)
    yield from build_svc_sensors(c, dev_names)
    yield from build_guest_sensors(c, dev_names)

    # --- Zertifikate --------------------------------------------------
    for cert in as_list(d.get("certs"), "certs"):
        cid = ident(cert)
        if not cid or days_left(cert) is None:
            continue

        def _cert(data: dict, cid: str = cid) -> dict | None:
            return find(data, "certs", cid, "certs")

        yield N64Sensor(
            c, f"cert_{cid}_days", ("cert_days", label(cert)), "certs",
            lambda data, f=_cert: days_left(f(data) or {}),
            attrs_fn=lambda data, f=_cert: _cert_attrs(f(data)),
            unit=UnitOfTime.DAYS, state_class=SensorStateClass.MEASUREMENT, icon="mdi:certificate", precision=0,
        )
        yield N64Sensor(
            c, f"cert_{cid}_expires", ("cert_expires", label(cert)), "certs",
            lambda data, f=_cert: parse_dt(first(f(data) or {}, *EXPIRY_KEYS)),
            device_class=SensorDeviceClass.TIMESTAMP, icon="mdi:calendar-alert",
        )

    # --- Honeypot64 (Zusammenfassung der letzten 24 h, alle 5 Minuten) -
    if isinstance(d.get("honeypot_stats"), dict):
        yield N64Sensor(
            c, "honeypot_events_24h", "honeypot_events_24h", "honeypot",
            lambda data: (data.get("honeypot_stats") or {}).get("events"),
            attrs_fn=lambda data: honeypot_attrs(data.get("honeypot_stats")),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:shield-bug",
        )
        yield N64Sensor(
            c, "honeypot_exploits_24h", "honeypot_exploits_24h", "honeypot",
            lambda data: honeypot_exploits(data.get("honeypot_stats")),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:bug",
        )

    # --- PROXY64 ------------------------------------------------------
    if d.get("cdn64_hosts") is not None:
        yield N64Sensor(
            c, "proxy_hosts", "proxy_hosts", "proxy64",
            lambda data: len(as_list(data.get("cdn64_hosts"), "hosts")),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:router-network",
        )


def honeypot_exploits(stats: dict | None) -> int | None:
    """Exploit-Versuche: alle Arten, die "exploit" enthalten (http:exploit, http:exploit:rce …)."""
    if not isinstance(stats, dict):
        return None
    return sum(
        int(k.get("count") or 0) for k in stats.get("by_kind") or [] if "exploit" in str(k.get("key", ""))
    )


def honeypot_attrs(stats: dict | None, top: int = 5) -> dict | None:
    if not isinstance(stats, dict):
        return None
    countries = sorted(stats.get("by_country") or [], key=lambda c: c.get("count") or 0, reverse=True)
    cves = sorted(stats.get("by_cve") or [], key=lambda c: c.get("count") or 0, reverse=True)
    sources = sorted(stats.get("top_sources") or [], key=lambda c: c.get("count") or 0, reverse=True)
    out = {
        "seit": stats.get("since"),
        "verschiedene_ips": stats.get("sources"),
        "exploit_versuche": honeypot_exploits(stats),
        "anmeldeversuche": stats.get("logins"),
        "top_laender": [{"land": c.get("key"), "anzahl": c.get("count")} for c in countries[:top]],
        "top_quellen": [
            {"ip": c.get("key"), "land": c.get("country"), "anzahl": c.get("count")} for c in sources[:top]
        ],
    }
    if "by_cve" in stats:  # ab Node64 1.7.19: angegriffene Lücken
        out["top_luecken"] = [{"cve": c.get("key"), "anzahl": c.get("count")} for c in cves[:top]]
    return out


def _host_attrs(host: dict | None) -> dict | None:
    if not host:
        return None
    out = {k: host[k] for k in ("address", "kind", "group", "view") if host.get(k) not in (None, "")}
    return out or None


def _cert_attrs(cert: dict | None) -> dict | None:
    if not cert:
        return None
    out = {k: cert[k] for k in CERT_ATTRS if cert.get(k) is not None}
    return out or None
