"""Netzwerk-Schnittstellen von Proxmox-Hosts und NAS (z. B. nic0, vmbr0, eth0) als Sensoren am Host-Gerät.

Die Werte stehen als Dienste mit ``kind: "if"`` in ``/api/monitor64/hosts/{uid}`` –
demselben Endpunkt wie die Gäste. Nur Proxmox VE/PBS und NAS: Switches und Router liefern
oft Dutzende Ports. Ein NAS wird im Detail abgefragt, solange es Speicher-Sensoren hat.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfDataRate

from .guests import compact
from .helpers import as_list

if TYPE_CHECKING:
    from .coordinator import Node64Coordinator
    from .entity import Node64Entity

DATASET = "monitor_ifaces"  # Coordinator-Schlüssel: {host-uid: [Schnittstelle, ...]}
IFACE_HOST_KINDS = ("pve", "pbs", "nas")


@dataclass(frozen=True)
class IfaceMetric:
    api_unit: str
    unit: str
    device_class: SensorDeviceClass | None
    enabled: bool
    precision: int
    icon: str | None = None


# Messgröße bei der Node -> Sensor; Name unter entity.sensor.iface_<name> ("{name} …")
IFACE_METRICS: dict[str, IfaceMetric] = {
    "in": IfaceMetric("Mbit/s", UnitOfDataRate.MEGABITS_PER_SECOND, SensorDeviceClass.DATA_RATE, True, 2,
                      "mdi:download-network"),
    "out": IfaceMetric("Mbit/s", UnitOfDataRate.MEGABITS_PER_SECOND, SensorDeviceClass.DATA_RATE, True, 2,
                       "mdi:upload-network"),
    "util": IfaceMetric("%", PERCENTAGE, None, False, 1, "mdi:gauge"),
}
IFACE_SUFFIXES = tuple(f"_{m}" for m in IFACE_METRICS)


def iface_id(hid: str, key: str) -> str:
    """Kennung einer Schnittstelle: Host-uid und Dienst-Schlüssel, z. B. ``uid/if:nic0``."""
    return f"{hid}/{key}"


def iface_services(detail: Any) -> list[dict[str, Any]]:
    """Netzwerk-Schnittstellen aus der Antwort von ``/api/monitor64/hosts/{uid}``."""
    out = []
    for svc in as_list(detail, "services"):
        if svc.get("kind") == "if" and svc.get("key") and not svc.get("guest"):
            item = compact(svc)
            # "nic0 (1 Gbit/s)" -> "nic0"; die Geschwindigkeit ändert sich, der Name soll bleiben
            item["name"] = item["name"].split(" (", 1)[0]
            out.append(item)
    return out


def find_iface(data: dict | None, hid: str, key: str) -> dict | None:
    for i in ((data or {}).get(DATASET) or {}).get(hid) or []:
        if i.get("key") == key:
            return i
    return None


def current_iface_ids(data: dict | None, errors: dict[str, str]) -> set[str] | None:
    """Schnittstellen im aktuellen Abruf für das Aufräumen; None = keine verlässlichen Daten.

    Leer ist verlässlich – bei Abruffehlern führt der Coordinator den letzten Stand weiter.
    """
    data = data or {}
    if data.get("monitor_hosts") is None or "monitor_hosts" in errors:
        return None
    return {iface_id(hid, i["key"]) for hid, items in (data.get(DATASET) or {}).items() for i in items}


def build_iface_sensors(c: Node64Coordinator, host_names: dict[str, str]) -> Iterable[Node64Entity]:
    from .entity import N64Sensor  # spät: entity -> coordinator -> interfaces

    for hid, items in ((c.data or {}).get(DATASET) or {}).items():
        if hid not in host_names:
            continue
        for iface in items:
            key = iface["key"]
            for name, spec in IFACE_METRICS.items():
                if name not in iface["metrics"] or iface["units"].get(name) != spec.api_unit:
                    continue

                def read(data: dict, hid: str = hid, key: str = key, name: str = name) -> Any:
                    v = ((find_iface(data, hid, key) or {}).get("metrics") or {}).get(name)
                    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

                yield N64Sensor(
                    c, f"iface_{iface_id(hid, key)}_{name}", (f"iface_{name}", iface["name"]), "monitor64",
                    read,
                    unit=spec.unit, device_class=spec.device_class,
                    state_class=SensorStateClass.MEASUREMENT, enabled=spec.enabled,
                    precision=spec.precision, icon=spec.icon,
                    sub=hid, sub_name=host_names[hid],
                )
