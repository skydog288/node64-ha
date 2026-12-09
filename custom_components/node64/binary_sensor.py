"""Binärsensoren: Erreichbarkeit, Module, Checks, Hosts, Zertifikate."""
from __future__ import annotations

from collections.abc import Iterable

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import Node64Coordinator
from .descriptions import BINARY_SENSORS
from .entity import N64Binary, Node64Entity, setup_discovery
from .guests import build_guest_binary_sensors
from .helpers import (
    as_list,
    days_left,
    find,
    find_module,
    first,
    get_path,
    ident,
    label,
    module_name,
    state_ok,
    state_text,
)
from .sensor import host_device_names
from .storage import build_svc_binary_sensors

WARN_DAYS = 14


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    setup_discovery(entry, async_add_entities, _build)


def _check_attrs(item: dict | None) -> dict | None:
    if not item:
        return None
    out = {k: item[k] for k in ("type", "target", "tags", "group", "paused") if item.get(k) not in (None, "", [])}
    nested = item.get("state")
    if isinstance(nested, dict):
        for k in ("state", "since", "last_check_at", "last_message", "last_reason", "consecutive_fail", "maintenance"):
            if nested.get(k) not in (None, ""):
                out[k] = nested[k]
    else:
        out.update({k: item[k] for k in ("status", "state", "last_error", "message") if item.get(k) not in (None, "")})
    return out or None


def _build(c: Node64Coordinator) -> Iterable[Node64Entity]:
    d = c.data

    yield N64Binary(
        c, "reachable", "reachable", "node",
        lambda _d: c.last_update_success,
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        always_available=True,
        category=EntityCategory.DIAGNOSTIC,
    )

    # --- Module -------------------------------------------------------
    for mod in as_list(d.get("modules"), "modules"):
        name = module_name(mod)
        if not name:
            continue
        yield N64Binary(
            c, f"module_{name}_running", ("module_running", name), "node",
            lambda data, n=name: _module_running(data, n),
            attrs_fn=lambda data, n=name: _module_attrs(data, n),
            device_class=BinarySensorDeviceClass.RUNNING,
        )
        yield N64Binary(
            c, f"module_{name}_problem", ("module_problem", name), "node",
            lambda data, n=name: bool(first(_module(data, n), "last_error", "error")),
            device_class=BinarySensorDeviceClass.PROBLEM,
            category=EntityCategory.DIAGNOSTIC,
        )

    # --- Feste Liste (z. B. DNS64-Filter pausiert) -------------------
    for desc in BINARY_SENSORS:
        if not isinstance(d.get(desc.source), dict):
            continue
        yield N64Binary(
            c, desc.uid, desc.key, desc.group,
            lambda data, k=desc.source, p=desc.path: _bool(get_path(data.get(k), p)),
            device_class=desc.device_class,
            enabled=desc.enabled,
            category=desc.category,
            icon=desc.icon,
        )

    # --- Healthchecks -------------------------------------------------
    for item in as_list(d.get("checks"), "checks"):
        cid = ident(item)
        if not cid or state_text(item) is None:
            continue
        yield N64Binary(
            c, f"check_{cid}", ("check", label(item)), "healthchecks",
            lambda data, cid=cid: state_ok(find(data, "checks", cid, "checks") or {}),
            attrs_fn=lambda data, cid=cid: _check_attrs(find(data, "checks", cid, "checks")),
            device_class=BinarySensorDeviceClass.CONNECTIVITY,
        )
    if d.get("checks") is not None:
        yield N64Binary(
            c, "any_check_down", "any_check_down", "healthchecks",
            lambda data: any(state_ok(x) is False for x in as_list(data.get("checks"), "checks")),
            device_class=BinarySensorDeviceClass.PROBLEM,
        )

    # --- Monitor64 ----------------------------------------------------
    if d.get("monitor_problems") is not None:
        yield N64Binary(
            c, "monitor_any_problem", "monitor_any_problem", "monitor64",
            lambda data: len(as_list(data.get("monitor_problems"), "problems")) > 0,
            device_class=BinarySensorDeviceClass.PROBLEM,
        )
    hosts = as_list(d.get("monitor_hosts"), "hosts")
    dev_names = host_device_names(hosts)
    for host in hosts:
        hid = ident(host)
        if not hid or state_text(host) is None:
            continue
        yield N64Binary(
            c, f"host_{hid}_problem", "host_problem", "monitor64",
            lambda data, hid=hid: _problem(find(data, "monitor_hosts", hid, "hosts")),
            device_class=BinarySensorDeviceClass.PROBLEM,
            sub=hid, sub_name=dev_names[hid],
        )
    yield from build_svc_binary_sensors(c, dev_names)
    yield from build_guest_binary_sensors(c, dev_names)

    # --- Zertifikate --------------------------------------------------
    for cert in as_list(d.get("certs"), "certs"):
        cid = ident(cert)
        if not cid or days_left(cert) is None:
            continue
        yield N64Binary(
            c, f"cert_{cid}_expiring", ("cert_expiring", label(cert)), "certs",
            lambda data, cid=cid: _expiring(find(data, "certs", cid, "certs")),
            device_class=BinarySensorDeviceClass.PROBLEM,
        )

    # --- PROXY64-Hosts ------------------------------------------------
    for host in as_list(d.get("cdn64_hosts"), "hosts"):
        hid = ident(host)
        if not hid or state_text(host) is None:
            continue
        yield N64Binary(
            c, f"proxy_{hid}", ("proxy_host", label(host)), "proxy64",
            lambda data, hid=hid: state_ok(find(data, "cdn64_hosts", hid, "hosts") or {}),
            device_class=BinarySensorDeviceClass.CONNECTIVITY,
        )


def _module(data: dict, name: str) -> dict:
    return find_module(data, name) or {}


def _module_running(data: dict, name: str) -> bool | None:
    m = _module(data, name)
    if not m:
        return None
    running = m.get("running")
    if isinstance(running, bool):
        return running
    enabled = m.get("enabled")
    return enabled if isinstance(enabled, bool) else None


def _module_attrs(data: dict, name: str) -> dict | None:
    m = _module(data, name)
    out = {k: m[k] for k in ("version", "enabled", "last_error") if m.get(k) not in (None, "")}
    return out or None


def _bool(v: object) -> bool | None:
    return v if isinstance(v, bool) else None


def _problem(item: dict | None) -> bool | None:
    ok = state_ok(item or {})
    return None if ok is None else not ok


def _expiring(cert: dict | None) -> bool | None:
    days = days_left(cert or {})
    return None if days is None else days < WARN_DAYS
