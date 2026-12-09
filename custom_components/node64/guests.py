"""Monitor64-Gäste: VMs, LXC-Container und Docker-Container als eigene Geräte.

Die Host-Liste (``/api/monitor64/hosts``) kennt keine Gäste. Sie stehen als Dienste
mit ``guest: true`` in ``/api/monitor64/hosts/{uid}``: VMs und LXCs eines Proxmox-Hosts
(``category: "guests"``), Container eines Docker-Hosts (``category: "docker"``).
Jeder Gast bekommt ein Gerät unter seinem Host; seine Messwerte (``metrics``) werden
zu Sensoren.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfDataRate, UnitOfInformation
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .helpers import as_list, ident

if TYPE_CHECKING:
    from .coordinator import Node64Coordinator
    from .entity import Node64Entity

DATASET = "monitor_guests"  # Coordinator-Schlüssel: {host-uid: [Gast, ...]}
CATEGORY_CONTAINERS = "docker"  # alle anderen Gast-Kategorien zählen als VM/LXC

MODELS = {"vm": "VM", "lxc": "LXC", "ct": "LXC", "ctr": "Docker-Container"}


@dataclass(frozen=True)
class GuestMetric:
    """Messwert eines Gasts; ``api_unit`` muss zur Antwort der Node passen.

    Mit ``of`` ist es die Bezugsgröße (``max``) dieses Messwerts statt eines eigenen Werts,
    z. B. RAM gesamt aus ``mem``; ``api_unit`` gilt dann für ``of``.
    """

    api_unit: str | None
    unit: str | None = None
    device_class: SensorDeviceClass | None = None
    enabled: bool = True
    suggested_unit: str | None = None
    precision: int | None = None
    icon: str | None = None
    of: str | None = None


# Name der Messgröße bei der Node -> Sensor; Name unter entity.sensor.guest_<name>
GUEST_METRICS: dict[str, GuestMetric] = {
    "cpu": GuestMetric("%", PERCENTAGE, precision=1, icon="mdi:cpu-64-bit"),
    "mem": GuestMetric("%", PERCENTAGE, precision=1, icon="mdi:memory"),
    "disk": GuestMetric("%", PERCENTAGE, precision=1, icon="mdi:harddisk"),
    "mem_total": GuestMetric(
        "%", UnitOfInformation.BYTES, SensorDeviceClass.DATA_SIZE,
        suggested_unit=UnitOfInformation.GIGABYTES, precision=1, icon="mdi:memory", of="mem",
    ),
    "disk_total": GuestMetric(
        "%", UnitOfInformation.BYTES, SensorDeviceClass.DATA_SIZE,
        suggested_unit=UnitOfInformation.GIGABYTES, precision=1, icon="mdi:harddisk", of="disk",
    ),
    "mem_used": GuestMetric(
        "B", UnitOfInformation.BYTES, SensorDeviceClass.DATA_SIZE, enabled=False,
        suggested_unit=UnitOfInformation.MEBIBYTES, precision=0,
    ),
    "net_in": GuestMetric(
        "Mbit/s", UnitOfDataRate.MEGABITS_PER_SECOND, SensorDeviceClass.DATA_RATE, precision=2,
    ),
    "net_out": GuestMetric(
        "Mbit/s", UnitOfDataRate.MEGABITS_PER_SECOND, SensorDeviceClass.DATA_RATE, precision=2,
    ),
    "read": GuestMetric(
        "B/s", UnitOfDataRate.BYTES_PER_SECOND, SensorDeviceClass.DATA_RATE, enabled=False,
        suggested_unit=UnitOfDataRate.KIBIBYTES_PER_SECOND, precision=1,
    ),
    "write": GuestMetric(
        "B/s", UnitOfDataRate.BYTES_PER_SECOND, SensorDeviceClass.DATA_RATE, enabled=False,
        suggested_unit=UnitOfDataRate.KIBIBYTES_PER_SECOND, precision=1,
    ),
    "restarts": GuestMetric(None, enabled=False, icon="mdi:restart"),
}

# Endungen der uids je Gast (für das Aufräumen)
GUEST_SUFFIXES = ("_state", "_running", *(f"_{m}" for m in GUEST_METRICS))


def guest_id(hid: str, key: str) -> str:
    """Kennung eines Gasts: Host-uid und Dienst-Schlüssel, z. B. ``uid/vm:101``."""
    return f"{hid}/{key}"


def _name(svc: dict) -> str:
    for k in ("custom_name", "name"):
        v = svc.get(k)
        if isinstance(v, str) and v and not v.startswith("i18n:"):
            return v
    return str(svc.get("key"))


def compact(svc: dict) -> dict[str, Any]:
    """Nur die Felder eines Gasts, die die Entitäten brauchen."""
    metrics: dict[str, Any] = {}
    units: dict[str, Any] = {}
    maxes: dict[str, Any] = {}  # Bezugsgröße eines Messwerts, z. B. RAM oder Speicher gesamt in B
    for m in svc.get("metrics") or []:
        if isinstance(m, dict) and isinstance(m.get("name"), str):
            metrics[m["name"]] = m.get("value")
            units[m["name"]] = m.get("unit")
            if m.get("max") is not None:
                maxes[m["name"]] = m["max"]
    return {
        "key": str(svc["key"]),
        "name": _name(svc),
        "kind": svc.get("kind"),
        "category": svc.get("category"),
        "state": svc.get("state"),
        "soll": svc.get("soll"),
        # Seit Node64 1.7.21 bleibt ein verschwundener Dienst mit Zustand warn (Platte: crit) in der Liste
        "vanished": svc.get("vanished") is True,
        "metrics": metrics,
        "units": units,
        "maxes": maxes,
    }


def guest_services(detail: Any, guests: bool, containers: bool) -> list[dict[str, Any]]:
    """Gäste aus der Antwort von ``/api/monitor64/hosts/{uid}``, gefiltert nach den Optionen."""
    out = []
    for svc in as_list(detail, "services"):
        if svc.get("guest") is not True or not svc.get("key"):
            continue
        wanted = containers if svc.get("category") == CATEGORY_CONTAINERS else guests
        if wanted:
            out.append(compact(svc))
    return out


def find_guest(data: dict | None, hid: str, key: str) -> dict | None:
    for g in ((data or {}).get(DATASET) or {}).get(hid) or []:
        if g.get("key") == key:
            return g
    return None


def current_guest_ids(data: dict | None, errors: dict[str, str]) -> set[str] | None:
    """Gäste im aktuellen Abruf für das Aufräumen; None = keine verlässlichen Daten.

    Eine leere Menge ist hier verlässlich (Host gelöscht, Option aus): Fällt die Abfrage
    eines Hosts aus, führt der Coordinator dessen letzten Stand weiter.
    """
    data = data or {}
    if data.get("monitor_hosts") is None or "monitor_hosts" in errors:
        return None
    guests = data.get(DATASET)
    if guests is None:
        return set()
    return {guest_id(hid, g["key"]) for hid, items in guests.items() for g in items}


def guest_device_info(c: Node64Coordinator, hid: str, guest: dict, host_device_id: str) -> DeviceInfo:
    """Gerät eines Gasts unter seinem Host (Registry-ID des Host-Geräts)."""
    eid = c.entry.entry_id
    kind = str(guest.get("kind") or "")
    return DeviceInfo(
        identifiers={(DOMAIN, f"{eid}_guest_{guest_id(hid, guest['key'])}")},
        name=guest["name"],
        manufacturer="ipv64.net",
        model=f"Monitor64 {MODELS.get(kind, kind.upper() or 'Gast')}",
        configuration_url=c.module_url("monitor64"),
        via_device_id=host_device_id,
    )


def is_guest_ident(entry_id: str, value: str) -> bool:
    return value.startswith(f"{entry_id}_guest_")


def _metric(name: str, of: str | None = None) -> Callable[[dict | None], Any]:
    def read(guest: dict | None) -> Any:
        if not guest:
            return None
        v = (guest.get("maxes") or {}).get(of) if of else (guest.get("metrics") or {}).get(name)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            return None
        return v

    return read


def build_guest_sensors(c: Node64Coordinator, host_names: dict[str, str]) -> Iterable[Node64Entity]:
    from .entity import N64Sensor  # spät: entity -> coordinator -> guests

    for hid, guest, dev in _guests(c, host_names):
        key = guest["key"]

        def _g(data: dict, hid: str = hid, key: str = key) -> dict | None:
            return find_guest(data, hid, key)

        gid = guest_id(hid, key)
        yield N64Sensor(
            c, f"guest_{gid}_state", "guest_state", "monitor64",
            lambda data, g=_g: (g(data) or {}).get("state"),
            attrs_fn=lambda data, g=_g: _attrs(g(data)),
            icon="mdi:server-network", device=dev,
        )
        for name, spec in GUEST_METRICS.items():
            src = spec.of or name
            if src not in guest["metrics"] or guest["units"].get(src) != spec.api_unit:
                continue
            if spec.of and _metric(name, spec.of)(guest) is None:
                continue  # keine Bezugsgröße
            read = _metric(name, spec.of)
            yield N64Sensor(
                c, f"guest_{gid}_{name}", f"guest_{name}", "monitor64",
                lambda data, g=_g, r=read: r(g(data)),
                unit=spec.unit, device_class=spec.device_class,
                state_class=SensorStateClass.MEASUREMENT, enabled=spec.enabled,
                suggested_unit=spec.suggested_unit, precision=spec.precision,
                icon=spec.icon, device=dev,
            )


def build_guest_binary_sensors(c: Node64Coordinator, host_names: dict[str, str]) -> Iterable[Node64Entity]:
    from .entity import N64Binary

    for hid, guest, dev in _guests(c, host_names):
        if "running" not in guest["metrics"]:
            continue
        key = guest["key"]

        def _running(data: dict, hid: str = hid, key: str = key) -> bool | None:
            v = ((find_guest(data, hid, key) or {}).get("metrics") or {}).get("running")
            return None if not isinstance(v, (int, float)) else v > 0

        yield N64Binary(
            c, f"guest_{guest_id(hid, key)}_running", "guest_running", "monitor64",
            _running,
            attrs_fn=lambda data, hid=hid, key=key: _attrs(find_guest(data, hid, key)),
            device_class=BinarySensorDeviceClass.RUNNING, device=dev,
        )


def _guests(c: Node64Coordinator, host_names: dict[str, str]) -> Iterable[tuple[str, dict, DeviceInfo]]:
    """(Host-uid, Gast, Gerät) für alle Gäste; legt das Host-Gerät vorher an."""
    guests = (c.data or {}).get(DATASET) or {}
    dev_reg = dr.async_get(c.hass)
    for hid, items in guests.items():
        if hid not in host_names or not items:
            continue
        # Das Host-Gerät muss existieren, bevor ein Gast darauf verweist
        host = dev_reg.async_get_or_create(
            config_entry_id=c.entry.entry_id, **c.device_info("monitor64", hid, host_names[hid])
        )
        for guest in items:
            yield hid, guest, guest_device_info(c, hid, guest, host.id)


def _attrs(guest: dict | None) -> dict | None:
    if not guest:
        return None
    out = {k: guest[k] for k in ("key", "kind", "soll") if guest.get(k) not in (None, "")}
    out["vanished"] = guest.get("vanished") is True
    return out


def hosts_to_poll(
    hosts_data: Any, known: set[str], probe: bool, guests: bool, containers: bool, storage: bool = False
) -> list[str]:
    """Hosts, deren Details abgefragt werden.

    Proxmox-Hosts immer (Netzwerk-Schnittstellen), Hosts mit Kachelwerten immer (Kachel,
    Datenträger), Docker-Hosts mit Containern, bekannte Hosts mit Gästen oder Speicher;
    beim Prüflauf alle – solange Gäste oder Speicher überhaupt gewünscht sind.
    """
    from .tiles import has_tiles  # spät: tiles -> guests
    any_details = guests or containers or storage
    out = []
    for host in as_list(hosts_data, "hosts"):
        hid = ident(host)
        if not hid:
            continue
        kind = host.get("kind")
        if (
            kind == "pve"
            or has_tiles(host)
            or (kind == "docker" and containers)
            or (any_details and (probe or hid in known))
        ):
            out.append(hid)
    return out
