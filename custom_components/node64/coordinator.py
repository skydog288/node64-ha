"""Datenabruf für Node64."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Node64Api,
    Node64AuthError,
    Node64ConnectionError,
    Node64NotFound,
)
from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    ENDPOINTS,
    GROUP_MODULES,
    GROUP_NAMES,
    METRICS_PATH,
    SLOW_ENDPOINTS,
)
from .helpers import as_list, first, parse_prometheus

_LOGGER = logging.getLogger(__name__)

REPROBE_EVERY = 10  # Zyklen, nach denen "404"-Endpunkte erneut geprüft werden


class Node64Coordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Holt alle Endpunkte (ausgeschaltete Module werden selten neu geprüft)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: Node64Api) -> None:
        interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self.entry = entry
        self.api = api
        self.raw: dict[str, Any] = {}
        self.errors: dict[str, str] = {}
        self._missing: set[str] = set()
        self._cycle = 0
        self._sem = asyncio.Semaphore(4)
        self.known_uids: set[str] = set()  # unique_ids der angelegten Entitäten
        self._slow_due: dict[str, float] = {}  # langsame Endpunkte: nächster Abruf (Unix-Zeit)

    async def _fetch(self, name: str, path: str, text: bool = False) -> Any:
        async with self._sem:
            return await self.api.request("GET", path, text=text)

    async def _async_update_data(self) -> dict[str, Any]:
        self._cycle += 1
        if self._cycle % REPROBE_EVERY == 0:
            self._missing.clear()

        jobs: list[tuple[str, str, bool]] = [
            (n, p, False) for n, p in ENDPOINTS.items() if n not in self._missing
        ]
        if "metrics" not in self._missing:
            jobs.append(("metrics", METRICS_PATH, True))
        now = dt_util.utcnow().timestamp()
        for name, (path, _interval) in SLOW_ENDPOINTS.items():
            if name not in self._missing and now >= self._slow_due.get(name, 0):
                jobs.append((name, path, False))

        results = await asyncio.gather(
            *(self._fetch(n, p, t) for n, p, t in jobs), return_exceptions=True
        )

        old = self.data or {}
        data: dict[str, Any] = {n: None for n in ENDPOINTS}
        # Langsame Endpunkte: letzten Stand übernehmen, bis sie wieder dran sind
        data.update({n: old.get(n) for n in SLOW_ENDPOINTS if n not in self._missing})
        data["metrics"] = []
        data["metrics_idx"] = {}
        errors: dict[str, str] = {}

        for (name, _path, _text), res in zip(jobs, results, strict=True):
            if isinstance(res, Node64AuthError):
                raise ConfigEntryAuthFailed(translation_domain=DOMAIN, translation_key="invalid_auth") from res
            if isinstance(res, Node64NotFound):
                self._missing.add(name)
                continue
            if isinstance(res, Node64ConnectionError) and name == "status":
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="cannot_connect",
                    translation_placeholders={"error": str(res)},
                ) from res
            if isinstance(res, BaseException):
                errors[name] = f"{type(res).__name__}: {res}"
                data[name] = old.get(name)  # letzten Stand behalten
                continue
            if name == "metrics":
                data["metrics"] = parse_prometheus(res) if isinstance(res, str) else []
                data["metrics_idx"] = {m["key"]: m["value"] for m in data["metrics"]}
                self.raw["metrics"] = (res or "")[:20000] if isinstance(res, str) else res
            else:
                data[name] = res
                self.raw[name] = res
                if name in SLOW_ENDPOINTS:
                    self._slow_due[name] = now + SLOW_ENDPOINTS[name][1]

        for name in self._missing:
            self.raw.pop(name, None)
        self.errors = errors
        data["_missing"] = sorted(self._missing)
        return data

    def node_version(self) -> str | None:
        d = self.data or {}
        v = first(d.get("version"), "version")
        if v is None and isinstance(d.get("version"), str):
            v = d["version"]
        if v is None:
            v = first(first(d.get("status"), "node"), "version")
        return str(v) if v is not None else None

    def _module(self, module: str) -> dict:
        for m in as_list((self.data or {}).get("modules"), "modules"):
            if m.get("name") == module:
                return m
        return {}

    def module_version(self, module: str) -> str | None:
        v = self._module(module).get("version")
        return str(v) if v else None

    def module_url(self, module: str) -> str:
        """Web-Oberfläche des Moduls (Pfad liefert die Node, z. B. "/dns64")."""
        path = self._module(module).get("path")
        return f"{self.api.base_url}{path}" if isinstance(path, str) and path.startswith("/") else self.api.base_url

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
        return DeviceInfo(
            identifiers={(DOMAIN, ident)},
            **naming,
            manufacturer="ipv64.net",
            model=f"Node64 {GROUP_NAMES.get(group, group)}".strip(),
            sw_version=self.module_version(module) if module and sub is None else None,
            configuration_url=self.module_url(module) if module else self.api.base_url,
            via_device=(DOMAIN, eid),
        )
