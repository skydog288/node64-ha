"""Monitor64-Kachelwerte und Datenträger-Füllstand aus den Host-Details.

Seit Node64 1.7.16 lassen sich Dienste eines Hosts "auf die Kachel" legen (z. B. Toner).
``/api/monitor64/hosts`` liefert für solche Hosts in ``meters`` nur noch diese Werte
(``label: "svc"``) – der Balken ``disk`` fehlt dann. Beides kommt deshalb hier aus
``/api/monitor64/hosts/{uid}``:

* ``DISK``: der vollste Datenträger in %, wie die Node ihn bildet (Dienste der Arten
  fs, zfs, store, ds; Messwert ``used`` in %; keine veralteten Werte).
* ``DATASET``: je Host die Dienste mit ``tile: true`` und ihr Messwert für die Kachel.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import UnitOfDataRate, UnitOfInformation, UnitOfTemperature

from .guests import compact
from .helpers import as_list

if TYPE_CHECKING:
    from .coordinator import Node64Coordinator
    from .entity import Node64Entity

DATASET = "monitor_tiles"  # Coordinator-Schlüssel: {host-uid: [Kachelwert, ...]}
DISK = "monitor_disk"  # Coordinator-Schlüssel: {host-uid: Füllstand in %}
DISK_KINDS = ("fs", "zfs", "store", "ds")
SKIP_METRICS = ("trend_days",)  # Prognose ("voll in … Tagen"), nie auf der Kachel

# Einheit der Node -> Geräteklasse in Home Assistant
DEVICE_CLASSES: dict[str, SensorDeviceClass] = {
    UnitOfTemperature.CELSIUS: SensorDeviceClass.TEMPERATURE,
    UnitOfInformation.BYTES: SensorDeviceClass.DATA_SIZE,
    UnitOfDataRate.BYTES_PER_SECOND: SensorDeviceClass.DATA_RATE,
    UnitOfDataRate.MEGABITS_PER_SECOND: SensorDeviceClass.DATA_RATE,
}


def has_tiles(host: dict) -> bool:
    """Hat der Host Kachelwerte gewählt? (Dann fehlt der disk-Balken in der Host-Liste.)"""
    return any(isinstance(m, dict) and m.get("label") == "svc" for m in host.get("meters") or [])


def _fresh(metric: Any) -> bool:
    return (
        isinstance(metric, dict)
        and isinstance(metric.get("name"), str)
        and isinstance(metric.get("value"), (int, float))
        and not isinstance(metric.get("value"), bool)
        and not metric.get("stale_at")
    )


def disk_from_detail(detail: Any) -> float | None:
    """Vollster Datenträger in % (wie der Balken "disk" der Node)."""
    best: float | None = None
    for svc in as_list(detail, "services"):
        if svc.get("kind") not in DISK_KINDS:
            continue
        for m in svc.get("metrics") or []:
            if _fresh(m) and m["name"] == "used" and m.get("unit") == "%" and (best is None or m["value"] > best):
                best = m["value"]
    return best


def tile_metric(svc: dict) -> dict | None:
    """Messwert für die Kachel wie bei der Node: Prozent mit Schwelle vor Prozent vor Schwelle vor dem ersten."""
    best, rank = None, 0
    for m in svc.get("metrics") or []:
        if not _fresh(m) or m["name"] in SKIP_METRICS:
            continue
        r = 1 + (2 if m.get("unit") == "%" else 0) + (1 if m.get("rule") else 0)
        if r > rank:
            best, rank = m, r
    return best


def tile_services(detail: Any) -> list[dict[str, Any]]:
    """Dienste mit ``tile: true`` samt gewähltem Messwert (Name, Einheit)."""
    out = []
    for svc in as_list(detail, "services"):
        if svc.get("tile") is not True or not svc.get("key"):
            continue
        item = compact(svc)
        if (m := tile_metric(svc)) is not None:
            item["metric"] = m["name"]
        out.append(item)
    return out


def tile_id(hid: str, key: str) -> str:
    return f"{hid}/{key}"


def find_tile(data: dict | None, hid: str, key: str) -> dict | None:
    for t in ((data or {}).get(DATASET) or {}).get(hid) or []:
        if t.get("key") == key:
            return t
    return None


def current_tile_ids(data: dict | None, errors: dict[str, str]) -> set[str] | None:
    """Kachelwerte im aktuellen Abruf für das Aufräumen; None = keine verlässlichen Daten.

    Leer ist verlässlich – bei Abruffehlern führt der Coordinator den letzten Stand weiter.
    """
    data = data or {}
    if data.get("monitor_hosts") is None or "monitor_hosts" in errors:
        return None
    return {tile_id(hid, t["key"]) for hid, items in (data.get(DATASET) or {}).items() for t in items}


def build_tile_sensors(c: Node64Coordinator, host_names: dict[str, str]) -> Iterable[Node64Entity]:
    """Ein Sensor je Kachelwert; der Messwert wird beim Anlegen festgelegt (Einheit bleibt stabil)."""
    from .entity import N64Sensor  # spät: entity -> coordinator -> tiles

    for hid, items in ((c.data or {}).get(DATASET) or {}).items():
        if hid not in host_names:
            continue
        for tile in items:
            metric = tile.get("metric")
            if not metric:
                continue
            key = tile["key"]
            unit = tile["units"].get(metric) or None

            def read(data: dict, hid: str = hid, key: str = key, metric: str = metric) -> Any:
                v = ((find_tile(data, hid, key) or {}).get("metrics") or {}).get(metric)
                return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

            yield N64Sensor(
                c, f"tile_{tile_id(hid, key)}", ("host_tile", tile["name"]), "monitor64",
                read,
                unit=unit, device_class=DEVICE_CLASSES.get(unit or ""),
                state_class=SensorStateClass.MEASUREMENT,
                precision=1 if unit == "%" else None, icon="mdi:view-dashboard-variant",
                sub=hid, sub_name=host_names[hid],
            )
