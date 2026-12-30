"""Aufräumen: Altlasten aus 0.1.0 und Einträge, die es auf der Node nicht mehr gibt.

Zwei Wege, beide vorsichtig:

* ``remove_legacy_entries`` (einmalig, Migration 1.2 -> 1.3): entfernt Entitäten,
  deren uid zu keinem Muster der festen Liste passt. Entscheidet nur über die
  *Form* der uid, nicht über aktuelle Daten – ein Aussetzer der Node kann hier
  nichts löschen.
* ``StaleEntryCleaner`` (laufend): entfernt Entitäten gelöschter Checks, Hosts,
  Monitor64-Gäste, -Schnittstellen, -Kachelwerte, -Speicher und -Jobs, Zertifikate,
  Proxy-Hosts und Module – erst wenn der Eintrag in
  ``MISSES_BEFORE_REMOVAL`` frischen Abrufen hintereinander fehlt, und nie, wenn
  die Node eine leere Liste oder einen Fehler liefert.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DETAIL_ERROR, DOMAIN
from .descriptions import BINARY_SENSORS, HOST_VALUES, SENSORS
from .guests import DATASET as GUESTS, GUEST_SUFFIXES, current_guest_ids, guest_id, is_guest_ident
from .helpers import as_list, can_run_check, check_ident, ident, module_name
from .interfaces import DATASET as IFACES, IFACE_SUFFIXES, current_iface_ids
from .storage import DATASET as STORAGE, SVC_SUFFIXES, current_svc_ids
from .tiles import DATASET as TILES, current_tile_ids
from .vpn64 import (
    CLI,
    CLI_SUFFIXES,
    CLIENTS as VPN_CLIENTS,
    DEV,
    DEV_SUFFIXES,
    FIXED as VPN_FIXED,
    SRV,
    SRV_SUFFIXES,
    STATUS as VPN_STATUS,
    current_client_ids,
    current_device_ids,
    current_server_ids,
    is_vpn_ident,
)

if TYPE_CHECKING:
    from .coordinator import Node64Coordinator

_LOGGER = logging.getLogger(__name__)

MISSES_BEFORE_REMOVAL = 3

# Feste uids außerhalb von descriptions.py
FIXED_UIDS = {
    "version",
    "reachable",
    "refresh",
    "checks_total",
    "checks_down",
    "checks_up",
    "any_check_down",
    "monitor_problems",
    "monitor_any_problem",
    "monitor_hosts",
    "proxy_hosts",
    "honeypot_events_24h",
    "honeypot_exploits_24h",
    *VPN_FIXED,
}


@dataclass(frozen=True)
class Family:
    """Einträge, die je Objekt einer Liste der Node entstehen."""

    prefix: str
    dataset: str  # Coordinator-Schlüssel
    list_key: str
    suffixes: tuple[str, ...]  # "" = uid ohne Endung (prefix + id)
    # Eigene Ermittlung der aktuellen ids (Daten, Fehler) -> ids oder None; sonst über list_key
    current: Callable[[dict | None, dict[str, str]], set[str] | None] | None = None
    # Kennung eines Objekts der Liste; muss zu den uids der Entitäten passen
    ident_fn: Callable[[dict], str | None] = ident


FAMILIES = (
    Family("check_", "checks", "checks", ("", "_latency", "_run"), ident_fn=check_ident),
    Family("host_", "monitor_hosts", "hosts", tuple(f"_{s}" for s in ("state", "problem", "disk", *HOST_VALUES))),
    # uid: guest_<host-uid>/<Dienst-Schlüssel>_<Messwert>, z. B. guest_abc/vm:101_cpu
    Family("guest_", GUESTS, "", GUEST_SUFFIXES, current=current_guest_ids),
    # uid: iface_<host-uid>/<Dienst-Schlüssel>_<Messwert>, z. B. iface_abc/if:nic0_in
    Family("iface_", IFACES, "", IFACE_SUFFIXES, current=current_iface_ids),
    # uid: tile_<host-uid>/<Dienst-Schlüssel>, z. B. tile_abc/printer:toner
    Family("tile_", TILES, "", ("",), current=current_tile_ids),
    # uid: svc_<host-uid>/<Dienst-Schlüssel>_<Messwert>, z. B. svc_abc/ds:backup_used
    Family("svc_", STORAGE, "", SVC_SUFFIXES, current=current_svc_ids),
    Family("cert_", "certs", "certs", ("_days", "_expires", "_expiring", "_renew")),
    Family("proxy_", "cdn64_hosts", "hosts", ("",)),
    Family("module_", "modules", "modules", ("_running", "_problem", "_switch"), ident_fn=module_name),
    # uid: vpnsrv_<uid>_running, vpndev_<uid>_rx, vpncli_<uid>_connected
    Family(SRV, VPN_STATUS, "", SRV_SUFFIXES, current=current_server_ids),
    Family(DEV, VPN_STATUS, "", DEV_SUFFIXES, current=current_device_ids),
    Family(CLI, VPN_CLIENTS, "", CLI_SUFFIXES, current=current_client_ids),
)


def static_uids() -> set[str]:
    return FIXED_UIDS | {d.uid for d in (*SENSORS, *BINARY_SENSORS)}


def parse_dynamic(uid: str) -> tuple[Family, str] | None:
    """(Familie, Objekt-id) für eine uid wie ``host_<uid>_cpu``; sonst None."""
    if uid in FIXED_UIDS:
        return None
    for fam in FAMILIES:
        if not uid.startswith(fam.prefix):
            continue
        rest = uid.removeprefix(fam.prefix)
        # Längste Endung zuerst ("_problem" vor "" usw.)
        for suffix in sorted(fam.suffixes, key=len, reverse=True):
            if suffix and rest.endswith(suffix) and len(rest) > len(suffix):
                return fam, rest.removesuffix(suffix)
            if not suffix and rest:
                return fam, rest
    return None


def is_current_uid(uid: str, static: set[str] | None = None) -> bool:
    return uid in (static if static is not None else static_uids()) or parse_dynamic(uid) is not None


def _remove_empty_devices(hass: HomeAssistant, entry: ConfigEntry, only: Callable[[str], bool]) -> int:
    """Geräte ohne Entitäten von diesem Config-Entry lösen (Hauptgerät nie)."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    removed = 0
    for dev in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        idents = {i for d, i in dev.identifiers if d == DOMAIN}
        if entry.entry_id in idents or not any(only(i) for i in idents):
            continue
        if er.async_entries_for_device(ent_reg, dev.id, include_disabled_entities=True):
            continue
        dev_reg.async_update_device(dev.id, remove_config_entry_id=entry.entry_id)
        removed += 1
    return removed


@callback
def remove_legacy_entries(hass: HomeAssistant, entry: ConfigEntry) -> tuple[int, int]:
    """Entitäten ohne Platz in der festen Liste entfernen; danach leere Geräte."""
    ent_reg = er.async_get(hass)
    prefix = f"{entry.entry_id}_"
    static = static_uids()
    removed = 0
    for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        uid = ent.unique_id.removeprefix(prefix)
        if ent.platform == DOMAIN and not is_current_uid(uid, static):
            ent_reg.async_remove(ent.entity_id)
            removed += 1
    devices = _remove_empty_devices(hass, entry, lambda _ident: True)
    return removed, devices


@callback
def remove_push_buttons(hass: HomeAssistant, entry: ConfigEntry, coordinator: Node64Coordinator) -> None:
    """Alte Run-Buttons für sicher erkannte Push-Checks entfernen."""
    if not coordinator.last_update_success or "checks" in coordinator.errors:
        return
    reg = er.async_get(hass)
    for check in as_list((coordinator.data or {}).get("checks"), "checks"):
        if can_run_check(check) or not (cid := check_ident(check)):
            continue
        uid = f"{entry.entry_id}_check_{cid}_run"
        if entity_id := reg.async_get_entity_id("button", DOMAIN, uid):
            reg.async_remove(entity_id)
            coordinator.known_uids.discard(uid)


class StaleEntryCleaner:
    """Entfernt Entitäten von Objekten, die die Node nicht mehr liefert."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, coordinator: Node64Coordinator) -> None:
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        self._misses: dict[str, int] = {}

    def _current_ids(self, fam: Family) -> set[str] | None:
        """ids der Objekte im aktuellen Abruf; None = Daten nicht frisch oder leer."""
        c = self.coordinator
        if (fam.dataset in (GUESTS, IFACES, TILES, STORAGE)
                and DETAIL_ERROR in (c.data or {}).get("_unsupported", [])):
            return None  # OpenAPI omission is not proof of removal
        if fam.current is not None:
            return fam.current(c.data, c.errors)
        data = (c.data or {}).get(fam.dataset)
        if data is None or fam.dataset in c.errors:
            return None
        ids = {i for i in (fam.ident_fn(x) for x in as_list(data, fam.list_key)) if i}
        return ids or None

    @callback
    def async_check(self) -> None:
        if not self.coordinator.last_update_success:
            return
        remove_push_buttons(self.hass, self.entry, self.coordinator)
        current = {fam.prefix: self._current_ids(fam) for fam in FAMILIES}
        ent_reg = er.async_get(self.hass)
        prefix = f"{self.entry.entry_id}_"
        removed = 0
        seen: set[str] = set()
        for ent in er.async_entries_for_config_entry(ent_reg, self.entry.entry_id):
            parsed = parse_dynamic(ent.unique_id.removeprefix(prefix))
            if parsed is None:
                continue
            fam, obj_id = parsed
            ids = current[fam.prefix]
            if ids is None:
                continue  # keine verlässlichen Daten für diese Familie
            if obj_id in ids:
                continue
            seen.add(ent.unique_id)
            misses = self._misses.get(ent.unique_id, 0) + 1
            if misses < MISSES_BEFORE_REMOVAL:
                self._misses[ent.unique_id] = misses
                continue
            _LOGGER.info("Node64: %s gibt es auf der Node nicht mehr, wird entfernt", ent.entity_id)
            ent_reg.async_remove(ent.entity_id)
            self.coordinator.known_uids.discard(ent.unique_id)
            removed += 1
        # Zähler nur für weiterhin fehlende Einträge behalten
        self._misses = {k: v for k, v in self._misses.items() if k in seen}
        if removed:
            eid = self.entry.entry_id
            _remove_empty_devices(
                self.hass,
                self.entry,
                lambda i: i.startswith(f"{eid}_monitor64_") or is_guest_ident(eid, i) or is_vpn_ident(eid, i),
            )


def host_device_is_stale(coordinator: Node64Coordinator, entry: ConfigEntry, device: dr.DeviceEntry) -> bool:
    """True, wenn das Gerät ein Monitor64-Host ist, den die Node nicht mehr liefert."""
    host_prefix = f"{entry.entry_id}_monitor64_"
    host_ids = {i.removeprefix(host_prefix) for d, i in device.identifiers if d == DOMAIN and i.startswith(host_prefix)}
    if not host_ids:
        return False
    data = coordinator.data or {}
    if data.get("monitor_hosts") is None or "monitor_hosts" in coordinator.errors:
        return False
    current = {ident(h) for h in as_list(data["monitor_hosts"], "hosts")}
    return not (host_ids & current)


def guest_device_is_stale(coordinator: Node64Coordinator, entry: ConfigEntry, device: dr.DeviceEntry) -> bool:
    """True, wenn das Gerät ein Monitor64-Gast ist, den die Node sicher nicht mehr liefert."""
    prefix = f"{entry.entry_id}_guest_"
    ids = {i.removeprefix(prefix) for d, i in device.identifiers if d == DOMAIN and i.startswith(prefix)}
    if not ids:
        return False
    data = coordinator.data or {}
    if data.get("monitor_hosts") is None or "monitor_hosts" in coordinator.errors:
        return False
    if DETAIL_ERROR in data.get("_unsupported", []) or any(
        k.startswith(f"{DETAIL_ERROR}:") for k in coordinator.errors
    ):
        return False  # Details eines Hosts fehlen gerade – lieber nichts erlauben
    current = {guest_id(hid, g["key"]) for hid, items in (data.get(GUESTS) or {}).items() for g in items}
    return not (ids & current)


def vpn_device_is_stale(coordinator: Node64Coordinator, entry: ConfigEntry, device: dr.DeviceEntry) -> bool:
    """True, wenn das Gerät ein VPN64-Server, -Gerät oder eine Client-Verbindung ist, die es sicher nicht mehr gibt."""
    eid = entry.entry_id
    idents = {i for d, i in device.identifiers if d == DOMAIN and is_vpn_ident(eid, i)}
    if not idents:
        return False
    data, errors = coordinator.data or {}, coordinator.errors
    for ds in (VPN_STATUS, VPN_CLIENTS):
        if data.get(ds) is None or ds in errors:
            return False  # ohne frische Daten nichts erlauben
    current = {
        f"{eid}_vpn64_srv_{u}" for u in current_server_ids(data, errors) or set()
    } | {f"{eid}_vpndev_{u}" for u in current_device_ids(data, errors) or set()} | {
        f"{eid}_vpn64_cli_{u}" for u in current_client_ids(data, errors) or set()
    }
    return not (idents & current)
