"""Datenabruf für Node64."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any
from urllib.parse import quote

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Node64Api,
    Node64ApiError,
    Node64AuthError,
    Node64ConnectionError,
    Node64NotFound,
    Node64RateLimitError,
    Node64ResponseError,
    Node64TLSError,
)
from .capabilities import CapabilityManager
from .const import (
    CAPABILITY_LEGACY,
    CONF_CAPABILITY_MODE,
    CONF_MONITOR_CONTAINERS,
    CONF_MONITOR_GUESTS,
    CONF_MONITOR_STORAGE,
    CONF_SCAN_INTERVAL,
    DEFAULT_MONITOR_CONTAINERS,
    DEFAULT_MONITOR_GUESTS,
    DEFAULT_MONITOR_STORAGE,
    DEFAULT_SCAN_INTERVAL,
    DETAIL_ERROR,
    DOMAIN,
    ENDPOINTS,
    FAILURES_BEFORE_STALE,
    GROUP_MODULES,
    GROUP_NAMES,
    GUEST_PROBE_EVERY,
    METRICS_PATH,
    MONITOR_HOST_PATH,
    SLOW_ENDPOINTS,
)
from .guests import DATASET as GUESTS, guest_services, hosts_to_poll
from .helpers import as_list, find_module, first, ident, parse_prometheus
from .interfaces import DATASET as IFACES, IFACE_HOST_KINDS, iface_services
from .rate_limit import MAX_LOCAL_BACKOFF
from .storage import DATASET as STORAGE, storage_services
from .tiles import DATASET as TILES, DISK, disk_from_detail, tile_services
from .validation import validate_response

_LOGGER = logging.getLogger(__name__)

REPROBE_EVERY = 10  # Zyklen, nach denen "404"-Endpunkte erneut geprüft werden


type Node64ConfigEntry = ConfigEntry[Node64Coordinator]


class Node64Coordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Holt alle Endpunkte (ausgeschaltete Module werden selten neu geprüft)."""

    def __init__(self, hass: HomeAssistant, entry: Node64ConfigEntry, api: Node64Api) -> None:
        interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self._base_interval = interval
        self._backoff_level = 0
        self._poll_retry_after = 0.0
        self._transient = False
        self.capabilities = CapabilityManager(entry.options.get(CONF_CAPABILITY_MODE, CAPABILITY_LEGACY))
        self._unsupported: set[str] = set()
        self.entry = entry
        self.api = api
        self.raw: dict[str, Any] = {}
        self.errors: dict[str, str] = {}
        self._missing: set[str] = set()
        self._failures: dict[str, int] = {}  # Quelle -> Fehlschläge hintereinander
        self._cycle = 0
        self._sem = asyncio.Semaphore(4)
        self.known_uids: set[str] = set()  # unique_ids der angelegten Entitäten
        self._slow_due: dict[str, float] = {}  # langsame Endpunkte: nächster Abruf (Unix-Zeit)
        self._guest_hosts: set[str] = set()  # Hosts, die beim letzten Abruf Gäste oder Speicher hatten

    @property
    def missing(self) -> list[str]:
        """Endpunkte, die mit 404 antworten (Modul aus oder unbekannt)."""
        return sorted(self._missing)

    def source_ok(self, name: str) -> bool:
        """False, wenn eine Quelle fehlt (404) oder ihr letzter Stand veraltet ist.

        ``name`` ist ein Endpunkt oder "monitor_host_detail:<uid>" für die Details eines Hosts.
        """
        if (name in self._missing or name in self._unsupported
                or (name.startswith(f"{DETAIL_ERROR}:") and DETAIL_ERROR in self._unsupported)
                or self._failures.get(name, 0) >= FAILURES_BEFORE_STALE):
            return False
        return name.startswith(f"{DETAIL_ERROR}:") or (self.data or {}).get(name) is not None

    def _count_failure(self, name: str, err: str, had_data: bool) -> bool:
        """Fehlschlag zählen; True, sobald der letzte Stand als veraltet gilt (einmalige Meldung im Log)."""
        count = self._failures[name] = self._failures.get(name, 0) + 1
        if count == FAILURES_BEFORE_STALE and had_data:
            _LOGGER.warning("Node64: %s antwortet nicht mehr (%s) – Werte gelten als veraltet", name, err)
        return count >= FAILURES_BEFORE_STALE

    def _count_success(self, name: str) -> None:
        if self._failures.pop(name, 0) >= FAILURES_BEFORE_STALE:
            _LOGGER.info("Node64: %s antwortet wieder", name)

    async def _fetch(self, name: str, path: str, text: bool = False) -> Any:
        async with self._sem:
            response = validate_response(name, await self.api.request("GET", path, text=text))
            if name == "metrics" and not parse_prometheus(response):
                raise Node64ResponseError("Keine gültigen Prometheus-Messwerte")
            return response

    def _record_transient(self, err: BaseException) -> None:
        if isinstance(err, Node64RateLimitError):
            self._poll_retry_after = max(self._poll_retry_after, err.retry_after)
            self._transient = True
        elif isinstance(err, Node64ConnectionError) or isinstance(err, Node64ApiError) and err.status >= 500:
            self._transient = True

    async def _async_update_data(self) -> dict[str, Any]:
        self._poll_retry_after = 0.0
        self._transient = False
        try:
            return await self._poll()
        finally:
            # Back off on transient failures, then gradually recover after clean polls.
            if self._transient:
                self._backoff_level = min(6, self._backoff_level + 1)
            else:
                self._backoff_level = max(0, self._backoff_level - 1)
            delay = max(
                self._base_interval,
                min(MAX_LOCAL_BACKOFF, self._base_interval * 2 ** self._backoff_level),
                self._poll_retry_after,
            )
            interval = timedelta(seconds=delay)
            if self.update_interval != interval:
                self.update_interval = interval

    async def _poll(self) -> dict[str, Any]:
        self._cycle += 1
        if self._cycle % REPROBE_EVERY == 0:
            self._missing.clear()

        # Status is always mandatory, even in strict mode. Avoid sending a burst
        # of optional requests when the node is unavailable or rate-limited.
        try:
            status = await self._fetch("status", ENDPOINTS["status"])
            version = first(first(status, "node"), "version")
            if await self.capabilities.refresh(self.api, str(version) if version is not None else self.node_version()):
                self._missing.clear()
                self._slow_due.clear()
        except Node64AuthError as err:
            raise ConfigEntryAuthFailed(translation_domain=DOMAIN, translation_key="invalid_auth") from err
        except Node64TLSError as err:
            self._record_transient(err)
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="tls_error") from err
        except Exception as err:
            self._record_transient(err)
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="cannot_connect") from err

        candidates = {**ENDPOINTS, "metrics": METRICS_PATH, DETAIL_ERROR: MONITOR_HOST_PATH,
                      **{n: p for n, (p, _) in SLOW_ENDPOINTS.items()}}
        self._unsupported = {n for n, p in candidates.items() if not self.capabilities.supports(p)}
        jobs: list[tuple[str, str, bool]] = [
            (n, p, False) for n, p in ENDPOINTS.items()
            if n != "status" and n not in self._missing and n not in self._unsupported
        ]
        if "metrics" not in self._missing and "metrics" not in self._unsupported:
            jobs.append(("metrics", METRICS_PATH, True))
        now = dt_util.utcnow().timestamp()
        for name, (path, _interval) in SLOW_ENDPOINTS.items():
            if name not in self._missing and name not in self._unsupported and now >= self._slow_due.get(name, 0):
                jobs.append((name, path, False))

        results = await asyncio.gather(
            *(self._fetch(n, p, t) for n, p, t in jobs), return_exceptions=True
        )

        old = self.data or {}
        data: dict[str, Any] = {n: None for n in ENDPOINTS}
        # Langsame Endpunkte: letzten Stand übernehmen, bis sie wieder dran sind
        data.update({n: old.get(n) for n in SLOW_ENDPOINTS if n not in self._missing and n not in self._unsupported})
        data["status"] = self.raw["status"] = status
        self._count_success("status")
        data["metrics"] = []
        data["metrics_idx"] = {}
        errors: dict[str, str] = {}
        vpn_updated = dict(old.get("_vpn_updated") or {})

        for (name, _path, _text), res in zip(jobs, results, strict=True):
            if isinstance(res, Node64AuthError):
                raise ConfigEntryAuthFailed(translation_domain=DOMAIN, translation_key="invalid_auth") from res
            if isinstance(res, Node64NotFound):
                self._missing.add(name)
                self._failures.pop(name, None)
                continue
            if isinstance(res, BaseException):
                self._record_transient(res)
                errors[name] = f"{type(res).__name__}: {res}"
                data[name] = old.get(name)  # letzten Stand behalten
                if name == "metrics":
                    data["metrics"] = old.get("metrics") or []
                    data["metrics_idx"] = old.get("metrics_idx") or {}
                self._count_failure(name, type(res).__name__, bool(data[name]))
                continue
            self._count_success(name)
            if name.startswith("vpn64_"):
                vpn_updated[name] = now
            if name == "metrics":
                data["metrics"] = parse_prometheus(res) if isinstance(res, str) else []
                data["metrics_idx"] = {m["key"]: m["value"] for m in data["metrics"]}
                self.raw["metrics"] = (res or "")[:20000] if isinstance(res, str) else res
            else:
                data[name] = res
                self.raw[name] = res
                if name in SLOW_ENDPOINTS:
                    self._slow_due[name] = now + SLOW_ENDPOINTS[name][1]

        data.update(await self._update_host_details(data, old, errors))

        for name in self._missing | self._unsupported:
            self.raw.pop(name, None)
            vpn_updated.pop(name, None)
        self.errors = errors
        data["_missing"] = sorted(self._missing)
        data["_unsupported"] = sorted(self._unsupported)
        data["_fetched"] = now
        data["_vpn_updated"] = vpn_updated  # only successful VPN source samples
        return data

    async def _update_host_details(
        self, data: dict[str, Any], old: dict[str, Any], errors: dict[str, str]
    ) -> dict[str, Any]:
        """Details der Monitor64-Hosts: Gäste, Netzwerk-Schnittstellen (Proxmox), Kachelwerte, Datenträger,
        Speicher, Laufwerke und Backup-Jobs.

        Gäste sind None, wenn sie in den Optionen ganz ausgeschaltet sind.
        """
        opts = self.entry.options
        guests = opts.get(CONF_MONITOR_GUESTS, DEFAULT_MONITOR_GUESTS)
        containers = opts.get(CONF_MONITOR_CONTAINERS, DEFAULT_MONITOR_CONTAINERS)
        storage = opts.get(CONF_MONITOR_STORAGE, DEFAULT_MONITOR_STORAGE)
        want_guests = guests or containers
        if data.get("monitor_hosts") is None or DETAIL_ERROR in self._unsupported:
            return {GUESTS: None if not want_guests else {}, IFACES: {}, TILES: {}, DISK: {}, STORAGE: {}}
        old_sets = {name: old.get(name) or {} for name in (GUESTS, IFACES, TILES, DISK, STORAGE)}
        kinds = {ident(h): h.get("kind") for h in as_list(data["monitor_hosts"], "hosts")}
        probe = self._cycle % GUEST_PROBE_EVERY == 1
        hids = hosts_to_poll(data["monitor_hosts"], self._guest_hosts, probe, guests, containers, storage)
        results = await asyncio.gather(
            *(self._fetch(GUESTS, MONITOR_HOST_PATH.format(uid=quote(h, safe=""))) for h in hids),
            return_exceptions=True,
        )
        out: dict[str, dict[str, Any]] = {GUESTS: {}, IFACES: {}, TILES: {}, DISK: {}, STORAGE: {}}
        for hid, res in zip(hids, results, strict=True):
            if isinstance(res, Node64AuthError):
                raise ConfigEntryAuthFailed(translation_domain=DOMAIN, translation_key="invalid_auth") from res
            if isinstance(res, Node64NotFound):
                self._guest_hosts.discard(hid)
                self._failures.pop(f"{DETAIL_ERROR}:{hid}", None)
                continue
            if isinstance(res, BaseException):
                self._record_transient(res)
                source = f"{DETAIL_ERROR}:{hid}"
                errors[source] = f"{type(res).__name__}: {res}"
                had_data = any(hid in old_set for old_set in old_sets.values())
                stale = self._count_failure(source, type(res).__name__, had_data)
                # letzten Stand behalten
                for name, old_set in old_sets.items():
                    if stale and name == DISK:
                        continue  # "Datenträger" hängt an der Host-Liste: veralteten Wert weglassen
                    if hid in old_set:
                        out[name][hid] = old_set[hid]
                continue
            self._count_success(f"{DETAIL_ERROR}:{hid}")
            if kinds.get(hid) in IFACE_HOST_KINDS and (ifaces := iface_services(res)):
                out[IFACES][hid] = ifaces
            if tiles := tile_services(res):
                out[TILES][hid] = tiles
            if (disk := disk_from_detail(res)) is not None:
                out[DISK][hid] = disk
            svcs = storage_services(res) if storage else []
            if svcs:
                out[STORAGE][hid] = svcs
            items = guest_services(res, guests, containers) if want_guests else []
            if items:
                out[GUESTS][hid] = items
            if items or svcs:
                self._guest_hosts.add(hid)
            else:
                self._guest_hosts.discard(hid)
        return {**out, GUESTS: out[GUESTS] if want_guests else None}

    def node_version(self) -> str | None:
        d = self.data or {}
        v = first(d.get("version"), "version")
        if v is None and isinstance(d.get("version"), str):
            v = d["version"]
        if v is None:
            v = first(first(d.get("status"), "node"), "version")
        return str(v) if v is not None else None

    def _module(self, module: str) -> dict:
        return find_module(self.data, module) or {}

    def module_version(self, module: str) -> str | None:
        v = self._module(module).get("version")
        return str(v) if v else None

    def module_url(self, module: str) -> str:
        """Web-Oberfläche des Moduls (Pfad liefert die Node, z. B. "/dns64")."""
        path = self._module(module).get("path")
        return f"{self.api.base_url}{path}" if isinstance(path, str) and path.startswith("/") else self.api.base_url

    def node_device_id(self) -> str | None:
        """Registry-ID des Hauptgeräts (legt async_setup_entry vor den Plattformen an)."""
        eid = self.entry.entry_id
        device = dr.async_get(self.hass).async_get_device_by_identifier((DOMAIN, eid), eid)
        return device.id if device else None

    def register_device(
        self, group: str = "node", sub: str | None = None, sub_name: str | None = None
    ) -> dr.DeviceEntry:
        """Legt das Gerät zu device_info() sofort im Geräte-Register an."""
        info = self.device_info(group, sub, sub_name)
        # Seit HA 2026.12 ist DeviceInfo eine Dataclass; Entpacken mit ** ist
        # veraltet und endet mit 2027.12. Ältere Versionen liefern ein dict.
        fields = info.as_dict() if hasattr(info, "as_dict") else info
        return dr.async_get(self.hass).async_get_or_create(config_entry_id=self.entry.entry_id, **fields)

    def device_info(self, group: str = "node", sub: str | None = None, sub_name: str | None = None) -> DeviceInfo:
        eid = self.entry.entry_id
        if group == "node" and sub is None:
            return DeviceInfo(
                identifiers={(DOMAIN, eid)},
                name=self.entry.title,
                manufacturer="ipv64.net",
                model="Node64",
                sw_version=self.node_version(),
                configuration_url=self.api.base_url,
            )
        ident = f"{eid}_{group}" + (f"_{sub}" if sub else "")
        module = GROUP_MODULES.get(group)
        # Gruppengeräte heißen "<Titel> <Gruppe>" (übersetzt, z. B. "… Zertifikate"),
        # Untergeräte wie Monitor64-Hosts tragen ihren eigenen Namen.
        naming: dict[str, Any] = (
            {"name": sub_name}
            if sub_name
            else {"translation_key": group, "translation_placeholders": {"title": self.entry.title}}
        )
        parent: dict[str, Any] = {"via_device_id": node} if (node := self.node_device_id()) else {}
        return DeviceInfo(
            identifiers={(DOMAIN, ident)},
            **naming,
            **parent,
            manufacturer="ipv64.net",
            model=f"Node64 {GROUP_NAMES.get(group, group)}".strip(),
            sw_version=self.module_version(module) if module and sub is None else None,
            configuration_url=self.module_url(module) if module else self.api.base_url,
        )
