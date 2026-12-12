"""Speicher, Laufwerke und Backup-Jobs eines Monitor64-Hosts als Sensoren am Host-Gerät.

Alles steht als Dienst in ``/api/monitor64/hosts/{uid}`` – demselben Endpunkt wie die Gäste:

* Speicher (``STORAGE_KINDS``): Dateisysteme, Proxmox-Storages, PBS-Datastores, ZFS-Pools
  und Volumes/Speicherpools eines NAS; Messwerte ``used`` (%), ``free`` (B) usw.
* Laufwerke (``kind: "disk"``): SMART- bzw. SNMP-Werte wie Temperatur und Verschleiß.
* Jobs (``kind: "job"``): Garbage Collection, Prune, Verify und Sync eines Proxmox Backup
  Servers; Messwerte ``age`` (h seit dem letzten Lauf) und ``failed``.
* Backups (``kind: "backup"``): Backups einzelner VMs/LXCs auf einem PBS, sofern in Monitor64
  übernommen; Messwerte ``age`` (h seit dem letzten Backup) und ``count`` (Snapshots).
* Systemwerte: RAM gesamt (``kind: "mem"``), Temperaturen (``kind: "temp"``, z. B. eines NAS),
  verfügbare Updates (``kind: "updates"``, Proxmox VE/PBS), Laufzeit (``kind: "uptime"``, z. B.
  NAS per SNMP) und der Hardware-Zustand eines NAS (``kind: "hw"``: System, Netzteil, Lüfter).
* USV (``kind: "ups"``, per NUT): Ladung, Restlaufzeit, Last und Eingangsspannung, dazu
  ``on_battery`` als Binärsensor „Batteriebetrieb“; Status-Teile und Modell als Attribute.

Gesamtgrößen (RAM, Speicher) stehen bei der Node als ``max`` am Messwert ``used``.

Jeder Dienst außer RAM und Laufzeit bekommt außerdem einen Problem-Sensor aus dem Zustand, den die
Node selbst bewertet (Schwellen, SMART, ZFS-Zustand, fehlgeschlagener Job, USV-Regeln wie Akku schwach
oder Überlast). RAM in % hat der Host schon aus der Host-Liste.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import (
    PERCENTAGE,
    UnitOfElectricPotential,
    UnitOfInformation,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.helpers.entity import EntityCategory

from .guests import compact
from .helpers import as_list, state_ok

if TYPE_CHECKING:
    from .coordinator import Node64Coordinator
    from .entity import Node64Entity

DATASET = "monitor_storage"  # Coordinator-Schlüssel: {host-uid: [Dienst, ...]}

STORAGE = "storage"
DRIVE = "drive"
JOB = "job"
BACKUP = "backup"
SYSTEM = "system"
UPS = "ups"

# Art des Dienstes bei der Node -> Gruppe
KIND_GROUPS: dict[str, str] = {
    "fs": STORAGE,
    "store": STORAGE,
    "ds": STORAGE,
    "zfs": STORAGE,
    "raid": STORAGE,
    "disk": DRIVE,
    "job": JOB,
    "backup": BACKUP,
    "mem": SYSTEM,
    "temp": SYSTEM,
    "updates": SYSTEM,
    "uptime": SYSTEM,
    "hw": SYSTEM,
    "ups": UPS,
}
# Kein Problem-Sensor: Zustand des RAMs zeigt schon der Host; Laufzeit hat keinen eigenen Zustand
NO_PROBLEM_KINDS = ("mem", "uptime")
# Vorsatz im Namen eines Speichers; der Rest kommt aus dem Schlüssel ("zfs:rpool" -> "ZFS rpool")
STORAGE_PREFIX = {"fs": "FS", "store": "Storage", "ds": "Datastore", "zfs": "ZFS", "raid": "Pool"}
# Art eines PBS-Jobs ("job:gc:…") -> Name
JOB_NAMES = {"gc": "Garbage Collection", "prune": "Prune", "verify": "Verify", "sync": "Sync"}
# trend_days: so viele Tage meldet die Node, wenn kein Trend absehbar ist
NO_TREND_DAYS = 1_000_000


@dataclass(frozen=True)
class SvcMetric:
    """Messwert eines Dienstes; ``api_unit`` muss zur Antwort der Node passen."""

    api_unit: str | None
    unit: str | None = None
    device_class: SensorDeviceClass | None = None
    enabled: bool = True
    suggested_unit: str | None = None
    precision: int | None = None
    icon: str | None = None
    category: EntityCategory | None = None
    of: str | None = None  # Bezugsgröße (``max``) dieses Messwerts statt eines eigenen Werts


# Gruppe -> Messgröße bei der Node -> Sensor; Name unter entity.sensor.svc_<messgröße> ("{name} …")
METRICS: dict[str, dict[str, SvcMetric]] = {
    STORAGE: {
        "used": SvcMetric("%", PERCENTAGE, precision=1, icon="mdi:harddisk"),
        "free": SvcMetric(
            "B", UnitOfInformation.BYTES, SensorDeviceClass.DATA_SIZE,
            suggested_unit=UnitOfInformation.GIGABYTES, precision=1, icon="mdi:harddisk",
        ),
        "total": SvcMetric(
            "%", UnitOfInformation.BYTES, SensorDeviceClass.DATA_SIZE,
            suggested_unit=UnitOfInformation.GIGABYTES, precision=1, icon="mdi:harddisk", of="used",
        ),
        "frag": SvcMetric("%", PERCENTAGE, enabled=False, precision=0, icon="mdi:puzzle-outline"),
        "trend_days": SvcMetric(
            "d", UnitOfTime.DAYS, SensorDeviceClass.DURATION, enabled=False, precision=0,
            icon="mdi:chart-line",
        ),
    },
    DRIVE: {
        "temp": SvcMetric("°C", UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE, precision=0),
        "wear": SvcMetric("%", PERCENTAGE, precision=0, icon="mdi:gauge"),
        "realloc": SvcMetric(None, enabled=False, icon="mdi:harddisk-remove", category=EntityCategory.DIAGNOSTIC),
        "media_err": SvcMetric(None, enabled=False, icon="mdi:alert", category=EntityCategory.DIAGNOSTIC),
        "crc": SvcMetric(None, enabled=False, icon="mdi:alert", category=EntityCategory.DIAGNOSTIC),
    },
    JOB: {
        "age": SvcMetric("h", UnitOfTime.HOURS, SensorDeviceClass.DURATION, precision=1, icon="mdi:history"),
        "failed": SvcMetric(None, enabled=False, icon="mdi:alert-circle"),
    },
    BACKUP: {
        "age": SvcMetric("h", UnitOfTime.HOURS, SensorDeviceClass.DURATION, precision=1, icon="mdi:backup-restore"),
        "count": SvcMetric(None, precision=0, icon="mdi:counter"),
    },
    SYSTEM: {
        "total": SvcMetric(
            "%", UnitOfInformation.BYTES, SensorDeviceClass.DATA_SIZE,
            suggested_unit=UnitOfInformation.GIGABYTES, precision=1, icon="mdi:memory", of="used",
        ),
        "temp": SvcMetric("°C", UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE, precision=0),
        "pending": SvcMetric(None, icon="mdi:package-up"),
        "uptime": SvcMetric(
            "s", UnitOfTime.SECONDS, SensorDeviceClass.DURATION, suggested_unit=UnitOfTime.DAYS, precision=1,
            icon="mdi:timer-outline",
        ),
    },
    UPS: {
        "charge": SvcMetric("%", PERCENTAGE, SensorDeviceClass.BATTERY, precision=0),
        "runtime": SvcMetric(
            "s", UnitOfTime.SECONDS, SensorDeviceClass.DURATION, suggested_unit=UnitOfTime.MINUTES,
            precision=0, icon="mdi:timer-sand",
        ),
        "load": SvcMetric("%", PERCENTAGE, precision=0, icon="mdi:gauge"),
        "input_voltage": SvcMetric(
            "V", UnitOfElectricPotential.VOLT, SensorDeviceClass.VOLTAGE, precision=0, icon="mdi:power-plug",
        ),
    },
}
# Hardware-Zustand eines NAS: "i18n:monitor64.snmp.psu_ok" -> Attribut "psu": "ok"
HW_PARTS = ("system", "psu", "fan")
HW_PREFIX = "i18n:monitor64.snmp."
# USV: "i18n:monitor64.txt.ups_online, i18n:monitor64.txt.ups_charging · …" -> ["online", "charging"]
UPS_PREFIX = "i18n:monitor64.txt.ups_"
UPS_ON_BATTERY = "on_battery"  # Messwert 0/1 -> Binärsensor „Batteriebetrieb“
# Name einer USV bei der Node: "ups (Legrand KEOR PDU 800)" -> NUT-Name und Modell
UPS_NAME = re.compile(r"^(?P<name>.+?) \((?P<model>.+)\)$")

# Endungen der uids je Dienst (für das Aufräumen)
SVC_SUFFIXES = (
    "_problem", f"_{UPS_ON_BATTERY}", *sorted({f"_{m}" for group in METRICS.values() for m in group}),
)


def svc_id(hid: str, key: str) -> str:
    """Kennung eines Dienstes: Host-uid und Dienst-Schlüssel, z. B. ``uid/ds:backup``."""
    return f"{hid}/{key}"


def _i18n_param(text: Any) -> str | None:
    """``i18n:monitor64.svc.fs?name=%2Fvolume1`` -> ``/volume1``; sonst None."""
    if not isinstance(text, str) or not text.startswith("i18n:") or "?" not in text:
        return None
    values = parse_qs(text.split("?", 1)[1]).get("name")
    return values[0] if values else None


def _raw_name(svc: dict) -> str | None:
    for k in ("custom_name", "name"):
        v = svc.get(k)
        if isinstance(v, str) and v:
            return _i18n_param(v) or (None if v.startswith("i18n:") else v)
    return None


def svc_label(svc: dict) -> str:
    """Anzeigename eines Dienstes für die Namen seiner Sensoren."""
    kind = str(svc.get("kind") or "")
    key = str(svc["key"])
    rest = key.split(":", 1)[1] if ":" in key else key
    if KIND_GROUPS.get(kind) == STORAGE:
        name = rest
        if kind == "fs" and (custom := svc.get("custom_name")) and not str(custom).startswith("i18n:"):
            name = str(custom)  # eigener Name aus Monitor64
        return f"{STORAGE_PREFIX[kind]} {name}"
    if kind == "job":
        job_type = rest.split(":", 1)[0]
        name = _raw_name(svc) or rest.split(":", 1)[-1]
        return f"{JOB_NAMES.get(job_type, job_type.capitalize())} {name}"
    if kind == "uptime":
        return ""  # Name kommt allein aus der Übersetzung ("Laufzeit")
    if kind == "ups":
        return ups_name(svc)[0] or rest  # "USV …" steht in der Übersetzung
    return _raw_name(svc) or rest


def ups_name(svc: dict) -> tuple[str | None, str | None]:
    """NUT-Name und Modell einer USV: ``ups (Legrand KEOR PDU 800)`` -> ``("ups", "Legrand KEOR PDU 800")``."""
    raw = _raw_name(svc)
    if not raw:
        return None, None
    if m := UPS_NAME.match(raw):
        return m["name"], m["model"]
    return raw, None


def ups_status(text: Any) -> list[str]:
    """Status-Teile einer USV aus dem Text der Node, z. B. ``["online", "charging"]``."""
    if not isinstance(text, str):
        return []
    out: list[str] = []
    for part in re.split(r"[·,]", text):
        token = part.strip()
        if token.startswith(UPS_PREFIX) and (status := token.removeprefix(UPS_PREFIX).split("?", 1)[0]):
            out.append(status)
    return out


def hw_parts(text: Any) -> dict[str, str]:
    """Teile des Hardware-Zustands aus dem Text der Node.

    ``i18n:monitor64.snmp.system_ok · i18n:monitor64.snmp.psu_ok · … · i18n:monitor64.snmp.model DS920+``
    -> ``{"system": "ok", "psu": "ok", "model": "DS920+"}``
    """
    out: dict[str, str] = {}
    if not isinstance(text, str):
        return out
    for part in (p.strip() for p in text.split("·")):
        if not part.startswith(HW_PREFIX):
            continue
        token, _, value = part.removeprefix(HW_PREFIX).partition(" ")
        if token == "model" and value:
            out["model"] = value.strip()
            continue
        name, _, status = token.partition("_")
        if name in HW_PARTS and status:
            out[name] = status
    return out


def storage_services(detail: Any) -> list[dict[str, Any]]:
    """Speicher, Laufwerke und Jobs aus der Antwort von ``/api/monitor64/hosts/{uid}``."""
    out = []
    for svc in as_list(detail, "services"):
        group = KIND_GROUPS.get(svc.get("kind"))
        if group is None or not svc.get("key") or svc.get("guest"):
            continue
        item = compact(svc)
        item["group"] = group
        item["name"] = svc_label(svc)
        if svc.get("kind") == "hw":
            item["hw"] = hw_parts(svc.get("text"))
        if group == UPS:
            ups: dict[str, Any] = {"status": ups_status(svc.get("text"))}
            if model := ups_name(svc)[1]:
                ups["model"] = model
            item["hw"] = ups
        out.append(item)
    return out


def find_svc(data: dict | None, hid: str, key: str) -> dict | None:
    for s in ((data or {}).get(DATASET) or {}).get(hid) or []:
        if s.get("key") == key:
            return s
    return None


def current_svc_ids(data: dict | None, errors: dict[str, str]) -> set[str] | None:
    """Dienste im aktuellen Abruf für das Aufräumen; None = keine verlässlichen Daten.

    Leer ist verlässlich – bei Abruffehlern führt der Coordinator den letzten Stand weiter.
    """
    data = data or {}
    if data.get("monitor_hosts") is None or "monitor_hosts" in errors:
        return None
    return {svc_id(hid, s["key"]) for hid, items in (data.get(DATASET) or {}).items() for s in items}


def _number(v: Any) -> float | int | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def read_metric(data: dict | None, hid: str, key: str, name: str, of: str | None = None) -> float | int | None:
    """Messwert ``name`` eines Dienstes; mit ``of`` die Bezugsgröße (``max``) des Messwerts ``of``."""
    svc = find_svc(data, hid, key) or {}
    if of:
        return _number((svc.get("maxes") or {}).get(of))
    v = _number((svc.get("metrics") or {}).get(name))
    if name == "trend_days" and v is not None and v >= NO_TREND_DAYS:
        return None  # kein Trend absehbar
    return v


def _items(c: Node64Coordinator, host_names: dict[str, str]) -> Iterable[tuple[str, dict]]:
    for hid, items in ((c.data or {}).get(DATASET) or {}).items():
        if hid in host_names:
            for item in items:
                yield hid, item


def build_svc_sensors(c: Node64Coordinator, host_names: dict[str, str]) -> Iterable[Node64Entity]:
    from .entity import N64Sensor  # spät: entity -> coordinator -> storage

    for hid, item in _items(c, host_names):
        key = item["key"]
        for name, spec in METRICS[item["group"]].items():
            src = spec.of or name
            if src not in item["metrics"] or item["units"].get(src) != spec.api_unit:
                continue
            if spec.of and _number((item.get("maxes") or {}).get(spec.of)) is None:
                continue  # keine Bezugsgröße
            yield N64Sensor(
                c, f"svc_{svc_id(hid, key)}_{name}",
                f"svc_{name}" if name == "uptime" else (f"svc_{name}", item["name"]), "monitor64",
                lambda data, hid=hid, key=key, name=name, of=spec.of: read_metric(data, hid, key, name, of),
                unit=spec.unit, device_class=spec.device_class,
                state_class=SensorStateClass.MEASUREMENT, enabled=spec.enabled,
                suggested_unit=spec.suggested_unit, precision=spec.precision,
                icon=spec.icon, category=spec.category,
                sub=hid, sub_name=host_names[hid],
            )


def read_on_battery(data: dict | None, hid: str, key: str) -> bool | None:
    """USV im Batteriebetrieb? None, wenn der Messwert fehlt."""
    v = read_metric(data, hid, key, UPS_ON_BATTERY)
    return None if v is None else bool(v)


def build_svc_binary_sensors(c: Node64Coordinator, host_names: dict[str, str]) -> Iterable[Node64Entity]:
    from .entity import N64Binary

    for hid, item in _items(c, host_names):
        key = item["key"]
        is_ups = item["group"] == UPS
        if is_ups and UPS_ON_BATTERY in item["metrics"]:
            yield N64Binary(
                c, f"svc_{svc_id(hid, key)}_{UPS_ON_BATTERY}", (f"svc_{UPS_ON_BATTERY}", item["name"]), "monitor64",
                lambda data, hid=hid, key=key: read_on_battery(data, hid, key),
                icon="mdi:battery-arrow-down",
                sub=hid, sub_name=host_names[hid],
            )
        if item.get("kind") in NO_PROBLEM_KINDS:
            continue

        def _problem(data: dict, hid: str = hid, key: str = key) -> bool | None:
            svc = find_svc(data, hid, key)
            ok = state_ok({"state": svc.get("state")}) if svc else None
            return None if ok is None else not ok

        yield N64Binary(
            c, f"svc_{svc_id(hid, key)}_problem", ("svc_ups" if is_ups else "svc_problem", item["name"]), "monitor64",
            _problem,
            attrs_fn=lambda data, hid=hid, key=key: _attrs(find_svc(data, hid, key)),
            device_class=BinarySensorDeviceClass.PROBLEM,
            sub=hid, sub_name=host_names[hid],
        )


def _attrs(svc: dict | None) -> dict | None:
    if not svc:
        return None
    out = {k: svc[k] for k in ("key", "kind", "state") if svc.get(k) not in (None, "")}
    # Verschwunden (z. B. Platte gezogen oder ausgefallen): Problem an, Messwerte unbekannt
    out["vanished"] = svc.get("vanished") is True
    out.update(svc.get("hw") or {})  # NAS: system, psu, fan, model; USV: status, model
    return out
