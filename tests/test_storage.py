"""Tests für Speicher, Laufwerke und Backup-Jobs je Monitor64-Host (Datastores, ZFS, SMART, PBS-Jobs).

Die Dienste folgen dem Aufbau echter Antworten von ``/api/monitor64/hosts/{uid}`` eines
Proxmox Backup Servers, eines Proxmox-VE-Hosts und eines Synology-NAS (Issue #1).
"""

from __future__ import annotations

import copy
from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.node64.cleanup import MISSES_BEFORE_REMOVAL, parse_dynamic
from custom_components.node64.const import CONF_MONITOR_STORAGE, DOMAIN, FAILURES_BEFORE_STALE
from custom_components.node64.storage import (
    hw_parts,
    read_metric,
    storage_services,
    svc_label,
    ups_name,
    ups_status,
)

from .conftest import ENTRY_DATA, FakeNode64Api

PBS = "uid-pbs"
DETAIL = f"/api/monitor64/hosts/{PBS}"


def _m(name: str, value: float, unit: str | None = None, **extra: object) -> dict:
    m: dict = {"name": name, "value": value, "status": {"state": "ok"}, **extra}
    if unit is not None:
        m["unit"] = unit
    return m


DATASTORE = {
    "key": "ds:WS-NAS", "name": "Datastore WS-NAS", "kind": "ds", "state": "ok", "category": "storage",
    "custom_name": "Datastore WS-NAS",
    "metrics": [_m("used", 51.9, "%", rule="fs.used"), _m("free", 8307084886016, "B"), _m("trend_days", 1e6, "d")],
}
ROOT = {
    "key": "fs:/", "name": "i18n:monitor64.svc.fs?name=%2F", "kind": "fs", "state": "ok", "category": "fs",
    "custom_name": "i18n:monitor64.svc.fs?name=%2F",
    "metrics": [_m("used", 19.6, "%"), _m("free", 167144058880, "B"), _m("trend_days", 118466.7, "d")],
}
SSD = {
    "key": "disk:S3YJNX0K447257B", "name": "sda (Samsung_SSD_860_EVO_250GB)", "kind": "disk", "state": "ok",
    "category": "disks", "detail": "smart",
    "metrics": [_m("temp", 29, "°C"), _m("wear", 1, "%"), _m("realloc", 0), _m("crc", 0)],
}
GC = {
    "key": "job:gc:WS-NAS", "name": "i18n:monitor64.svc.job_gc?name=WS-NAS", "kind": "job", "state": "ok",
    "category": "guests", "custom_name": "i18n:monitor64.svc.job_gc?name=WS-NAS",
    "metrics": [_m("age", 5.12, "h"), _m("failed", 0)],
}
VERIFY = {
    "key": "job:verify:v-dd4ecc8f-a503", "name": "i18n:monitor64.svc.job_verify?name=v-dd4ecc8f-a503+%28WS-NAS%29",
    "kind": "job", "state": "ok", "category": "guests",
    "metrics": [_m("age", 6.53, "h"), _m("failed", 0)],
}
CPU = {"key": "cpu", "name": "CPU", "kind": "cpu", "state": "ok", "metrics": [_m("util", 11.7, "%")]}


def _detail(*services: dict) -> dict:
    host = {"uid": PBS, "name": "WS-PBS01", "kind": "pbs"}
    return {"host": host, "state": "ok", "services": copy.deepcopy(list(services))}


def _add_pbs(api: FakeNode64Api, *services: dict) -> None:
    api.responses["/api/monitor64/hosts"].append(
        {"uid": PBS, "name": "WS-PBS01", "address": "192.0.2.20", "kind": "pbs", "state": "ok",
         "problems": 0, "services": 11, "cpu": 11.7, "ram": 4.5,
         "meters": [{"label": "cpu", "value": 11.7}, {"label": "disk", "value": 51.9}]}
    )
    api.responses[DETAIL] = _detail(*(services or (CPU, ROOT, SSD, DATASTORE, GC, VERIFY)))


# --- Hilfsfunktionen -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("svc", "expected"),
    [
        (DATASTORE, "Datastore WS-NAS"),
        (ROOT, "FS /"),
        ({"key": "fs:/volume1", "kind": "fs", "name": "i18n:monitor64.svc.fs?name=%2Fvolume1"}, "FS /volume1"),
        ({"key": "store:local-zfs", "kind": "store", "name": "i18n:monitor64.svc.store?name=local-zfs"},
         "Storage local-zfs"),
        ({"key": "zfs:rpool", "kind": "zfs", "name": "ZFS rpool"}, "ZFS rpool"),
        ({"key": "raid:Volume 1", "kind": "raid", "name": "i18n:monitor64.svc.storage_pool?name=Volume+1"},
         "Pool Volume 1"),
        (SSD, "sda (Samsung_SSD_860_EVO_250GB)"),
        ({"key": "disk:Disk 3", "kind": "disk", "name": "i18n:monitor64.svc.disk?name=Disk+3"}, "Disk 3"),
        (GC, "Garbage Collection WS-NAS"),
        (VERIFY, "Verify v-dd4ecc8f-a503 (WS-NAS)"),
        ({"key": "job:prune:s-91eb", "kind": "job", "name": "i18n:monitor64.svc.job_prune?name=s-91eb"},
         "Prune s-91eb"),
        ({"key": "job:tape:x", "kind": "job", "name": "i18n:monitor64.svc.job_tape"}, "Tape x"),
    ],
)
def test_svc_label(svc: dict, expected: str) -> None:
    assert svc_label(svc) == expected


def test_storage_services_picks_storage_drives_and_jobs() -> None:
    guest_ct = {"key": "ct:5111", "kind": "ct", "guest": True, "metrics": [_m("disk", 5.8, "%")]}
    iface = {"key": "if:eth0", "kind": "if", "metrics": [_m("in", 0.1, "Mbit/s")]}
    items = storage_services(_detail(CPU, ROOT, SSD, DATASTORE, GC, guest_ct, iface))
    assert [(i["key"], i["group"]) for i in items] == [
        ("fs:/", "storage"), ("disk:S3YJNX0K447257B", "drive"), ("ds:WS-NAS", "storage"), ("job:gc:WS-NAS", "job"),
    ]


def test_no_trend_is_unknown() -> None:
    data = {"monitor_storage": {PBS: storage_services(_detail(ROOT, DATASTORE))}}
    assert read_metric(data, PBS, "ds:WS-NAS", "trend_days") is None
    assert read_metric(data, PBS, "fs:/", "trend_days") == 118466.7


@pytest.mark.parametrize(
    ("uid", "obj"),
    [
        ("svc_uid-pbs/ds:WS-NAS_used", "uid-pbs/ds:WS-NAS"),
        ("svc_uid-pbs/fs:/tmp_free", "uid-pbs/fs:/tmp"),
        ("svc_uid-pve/disk:AA251730199_media_err", "uid-pve/disk:AA251730199"),
        ("svc_uid-pbs/job:gc:WS-NAS_problem", "uid-pbs/job:gc:WS-NAS"),
        ("svc_uid-pbs/ds:WS-NAS_trend_days", "uid-pbs/ds:WS-NAS"),
    ],
)
def test_svc_uid_is_dynamic(uid: str, obj: str) -> None:
    fam, obj_id = parse_dynamic(uid)
    assert (fam.prefix, obj_id) == ("svc_", obj)


# --- In Home Assistant -----------------------------------------------------------------------


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, times: int = 1) -> None:
    for _ in range(times):
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


def _eid(hass: HomeAssistant, entry: MockConfigEntry, domain: str, uid: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{uid}")


async def test_storage_drives_and_jobs_on_host_device(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    _add_pbs(fake_api)
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    ent_reg = er.async_get(hass)

    used = hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/ds:WS-NAS_used"))
    assert float(used.state) == 51.9
    assert used.attributes["unit_of_measurement"] == "%"
    assert used.attributes["friendly_name"] == "Monitor64 WS-PBS01 Datastore WS-NAS used"
    free = hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/ds:WS-NAS_free"))
    assert free.attributes["device_class"] == "data_size"
    assert float(free.state) == pytest.approx(8307.1, abs=0.1)  # GB
    assert float(hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/fs:/_used")).state) == 19.6

    temp = hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/disk:S3YJNX0K447257B_temp"))
    assert temp.state == "29"
    assert temp.attributes["friendly_name"] == "Monitor64 WS-PBS01 sda (Samsung_SSD_860_EVO_250GB) temperature"
    realloc = ent_reg.async_get(_eid(hass, e, "sensor", f"svc_{PBS}/disk:S3YJNX0K447257B_realloc"))
    assert realloc.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    trend = ent_reg.async_get(_eid(hass, e, "sensor", f"svc_{PBS}/ds:WS-NAS_trend_days"))
    assert trend.disabled_by is er.RegistryEntryDisabler.INTEGRATION

    gc = hass.states.get(_eid(hass, e, "binary_sensor", f"svc_{PBS}/job:gc:WS-NAS_problem"))
    assert gc.state == "off"
    assert gc.attributes["friendly_name"] == "Monitor64 WS-PBS01 Garbage Collection WS-NAS"
    assert gc.attributes["device_class"] == "problem"
    age = hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/job:verify:v-dd4ecc8f-a503_age"))
    assert float(age.state) == 6.53

    # Alles hängt am Gerät des Hosts
    host_dev = ent_reg.async_get(_eid(hass, e, "sensor", f"host_{PBS}_state")).device_id
    assert ent_reg.async_get(_eid(hass, e, "sensor", f"svc_{PBS}/ds:WS-NAS_used")).device_id == host_dev
    # Gewöhnliche Dienste (CPU) bekommen hier keine Sensoren
    assert _eid(hass, e, "sensor", f"svc_{PBS}/cpu_util") is None


async def test_problem_follows_node_state(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    _add_pbs(fake_api)
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    job = _eid(hass, e, "binary_sensor", f"svc_{PBS}/job:verify:v-dd4ecc8f-a503_problem")
    ds = _eid(hass, e, "binary_sensor", f"svc_{PBS}/ds:WS-NAS_problem")

    for svc in fake_api.responses[DETAIL]["services"]:
        if svc["key"] == "job:verify:v-dd4ecc8f-a503":
            svc["state"] = "crit"
        if svc["key"] == "ds:WS-NAS":
            svc["state"] = "warn"
            svc["metrics"][0]["value"] = 91.0
    await _tick(hass, freezer)
    assert hass.states.get(job).state == "on"
    assert hass.states.get(ds).state == "on"
    assert float(hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/ds:WS-NAS_used")).state) == 91.0


async def test_storage_host_polled_every_cycle(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Ein Host mit Speicher wird nach dem Prüflauf laufend abgefragt, Hosts ohne nicht."""
    _add_pbs(fake_api)
    await _setup(hass, mock_config_entry)
    fake_api.calls.clear()
    await _tick(hass, freezer)
    polled = {p for _m, p, _j in fake_api.calls if p.startswith("/api/monitor64/hosts/")}
    assert polled == {DETAIL, "/api/monitor64/hosts/uid-srv"}


async def test_option_off(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    _add_pbs(fake_api)
    entry = MockConfigEntry(
        domain=DOMAIN, title="Node64 192.0.2.15", unique_id="192.0.2.15:8080",
        data=dict(ENTRY_DATA), options={CONF_MONITOR_STORAGE: False},
    )
    await _setup(hass, entry)
    assert _eid(hass, entry, "sensor", f"svc_{PBS}/ds:WS-NAS_used") is None
    assert _eid(hass, entry, "binary_sensor", f"svc_{PBS}/job:gc:WS-NAS_problem") is None


async def test_removed_after_grace_period(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    _add_pbs(fake_api)
    await _setup(hass, mock_config_entry)
    uid = f"svc_{PBS}/job:gc:WS-NAS_age"
    assert _eid(hass, mock_config_entry, "sensor", uid) is not None

    fake_api.responses[DETAIL] = _detail(CPU, ROOT, SSD, DATASTORE, VERIFY)
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL - 1)
    assert _eid(hass, mock_config_entry, "sensor", uid) is not None
    await _tick(hass, freezer)
    assert _eid(hass, mock_config_entry, "sensor", uid) is None
    assert _eid(hass, mock_config_entry, "binary_sensor", f"svc_{PBS}/job:gc:WS-NAS_problem") is None
    assert _eid(hass, mock_config_entry, "sensor", f"svc_{PBS}/ds:WS-NAS_used") is not None


async def test_kept_when_host_detail_fails(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    _add_pbs(fake_api)
    await _setup(hass, mock_config_entry)
    used = _eid(hass, mock_config_entry, "sensor", f"svc_{PBS}/ds:WS-NAS_used")

    real = fake_api.request

    async def flaky(method: str, path: str, json: object = None, text: bool = False) -> object:
        if path == DETAIL:
            raise TimeoutError("zu langsam")
        return await real(method, path, json, text)

    fake_api.request = flaky  # type: ignore[method-assign]
    await _tick(hass, freezer, FAILURES_BEFORE_STALE - 1)
    assert float(hass.states.get(used).state) == 51.9

    # Danach gilt der Wert als veraltet; die Entität bleibt aber bestehen
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL + 1)
    assert _eid(hass, mock_config_entry, "sensor", f"svc_{PBS}/ds:WS-NAS_used") == used
    assert hass.states.get(used).state == "unavailable"


async def test_lxc_disk(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    """LXCs liefern ihre Belegung (``disk`` in %), VMs nicht."""
    ct = next(s for s in fake_api.responses["/api/monitor64/hosts/uid-srv"]["services"] if s["key"] == "ct:105")
    ct["metrics"].append(_m("disk", 5.77, "%", rule="fs.used", max=21474836480))
    await _setup(hass, mock_config_entry)
    assert float(hass.states.get(_eid(hass, mock_config_entry, "sensor", "guest_uid-srv/ct:105_disk")).state) == 5.77
    assert _eid(hass, mock_config_entry, "sensor", "guest_uid-srv/vm:101_disk") is None


async def test_vanished_disk_is_problem(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Ab Node64 1.7.21 bleibt eine gezogene/ausgefallene Platte als kritisch in der Liste (ohne Messwerte)."""
    _add_pbs(fake_api)
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    problem = _eid(hass, e, "binary_sensor", f"svc_{PBS}/disk:S3YJNX0K447257B_problem")
    temp = _eid(hass, e, "sensor", f"svc_{PBS}/disk:S3YJNX0K447257B_temp")
    assert hass.states.get(problem).attributes["vanished"] is False

    gone = {**SSD, "state": "crit", "vanished": True, "metrics": []}
    fake_api.responses[DETAIL] = _detail(CPU, ROOT, gone, DATASTORE, GC, VERIFY)
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL + 1)

    state = hass.states.get(problem)
    assert state.state == "on"
    assert state.attributes["vanished"] is True
    assert hass.states.get(temp).state == "unknown"


# --- Gesamtgrößen und Systemwerte (Issue #1) -------------------------------------------------

MEM = {
    "key": "mem", "name": "RAM", "kind": "mem", "state": "ok", "category": "system", "custom_name": "RAM",
    "metrics": [_m("used", 4.48, "%", max=16619606016), _m("avail", 15874666496, "B")],
}
UPDATES = {
    "key": "updates", "name": "Updates", "kind": "updates", "state": "ok", "category": "system",
    "custom_name": "Updates", "metrics": [_m("pending", 8)],
}
TEMP = {
    "key": "temp:system", "name": "i18n:monitor64.svc.temp?name=System", "kind": "temp", "state": "ok",
    "category": "system", "custom_name": "i18n:monitor64.svc.temp?name=System", "metrics": [_m("temp", 35, "°C")],
}
DATASTORE_MAX = {
    **DATASTORE,
    "metrics": [_m("used", 51.9, "%", max=17269122662400), _m("free", 8307084886016, "B", max=17269122662400)],
}


def test_system_labels() -> None:
    assert [svc_label(s) for s in (MEM, UPDATES, TEMP)] == ["RAM", "Updates", "System"]


async def test_totals_and_system_values(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    _add_pbs(fake_api, CPU, ROOT, DATASTORE_MAX, MEM, UPDATES, TEMP)
    await _setup(hass, mock_config_entry)
    e = mock_config_entry

    total = hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/ds:WS-NAS_total"))
    assert total.attributes["friendly_name"] == "Monitor64 WS-PBS01 Datastore WS-NAS total"
    assert total.attributes["device_class"] == "data_size"
    assert float(total.state) == pytest.approx(17269.1, abs=0.1)  # GB
    # Ohne max (ROOT) kein Sensor für gesamt
    assert _eid(hass, e, "sensor", f"svc_{PBS}/fs:/_total") is None

    ram = hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/mem_total"))
    assert ram.attributes["friendly_name"] == "Monitor64 WS-PBS01 RAM total"
    assert float(ram.state) == pytest.approx(16.6, abs=0.1)
    # RAM: keine weiteren Sensoren, kein Problem-Sensor
    assert _eid(hass, e, "sensor", f"svc_{PBS}/mem_used") is None
    assert _eid(hass, e, "binary_sensor", f"svc_{PBS}/mem_problem") is None

    updates = hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/updates_pending"))
    assert updates.state == "8"
    assert updates.attributes["friendly_name"] == "Monitor64 WS-PBS01 Updates available"
    assert hass.states.get(_eid(hass, e, "binary_sensor", f"svc_{PBS}/updates_problem")).state == "off"

    temp = hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/temp:system_temp"))
    assert temp.state == "35"
    assert temp.attributes["friendly_name"] == "Monitor64 WS-PBS01 System temperature"


@pytest.mark.parametrize(
    ("uid", "obj"),
    [
        ("svc_uid-pbs/ds:WS-NAS_total", "uid-pbs/ds:WS-NAS"),
        ("svc_uid-pbs/mem_total", "uid-pbs/mem"),
        ("svc_uid-pbs/updates_pending", "uid-pbs/updates"),
        ("guest_uid-srv/ct:105_mem_total", "uid-srv/ct:105"),
        ("guest_uid-srv/ct:105_disk_total", "uid-srv/ct:105"),
    ],
)
def test_new_uids_are_dynamic(uid: str, obj: str) -> None:
    _fam, obj_id = parse_dynamic(uid)
    assert obj_id == obj


async def test_guest_totals(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    """RAM gesamt für VMs und LXCs, Datenträger gesamt nur für LXCs (aus ``max``)."""
    services = fake_api.responses["/api/monitor64/hosts/uid-srv"]["services"]
    ct = next(s for s in services if s["key"] == "ct:105")
    next(m for m in ct["metrics"] if m["name"] == "mem")["max"] = 2147483648
    ct["metrics"].append(_m("disk", 5.77, "%", max=21474836480))
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    mem = hass.states.get(_eid(hass, e, "sensor", "guest_uid-srv/ct:105_mem_total"))
    assert mem.attributes["friendly_name"].endswith("RAM total")
    assert float(mem.state) == pytest.approx(2.1, abs=0.1)
    assert float(hass.states.get(_eid(hass, e, "sensor", "guest_uid-srv/ct:105_disk_total")).state) == pytest.approx(
        21.5, abs=0.1
    )
    # VM ohne max: keine Gesamtwerte
    assert _eid(hass, e, "sensor", "guest_uid-srv/vm:101_mem_total") is None
    assert _eid(hass, e, "sensor", "guest_uid-srv/vm:101_disk_total") is None


# --- Backups je Gast, Laufzeit, Hardware und Netzwerk eines NAS (Issue #1) -------------------

BACKUP_CT = {
    "key": "backup:WS-NAS/ct/150100", "name": "Backup ct/150100 (WS-NAS)", "kind": "backup", "state": "ok",
    "category": "guests", "custom_name": "Backup ct/150100 (WS-NAS)",
    "metrics": [_m("count", 14), _m("age", 9.51, "h")],
}
BACKUP_VM = {
    "key": "backup:WS-NAS/vm/200240", "name": "Backup vm/200240 (WS-NAS)", "kind": "backup", "state": "ok",
    "category": "guests", "custom_name": "Backup vm/200240 (WS-NAS)",
    "metrics": [_m("count", 14), _m("age", 9.41, "h")],
}
NAS = "uid-nas"
NAS_DETAIL = f"/api/monitor64/hosts/{NAS}"
UPTIME = {
    "key": "uptime", "name": "i18n:monitor64.svc.uptime", "kind": "uptime", "state": "ok", "category": "system",
    "custom_name": "i18n:monitor64.svc.uptime", "metrics": [_m("uptime", 650322, "s")],
}
SYNO = {
    "key": "syno:system", "name": "Synology System", "kind": "hw", "state": "ok", "category": "devices",
    "custom_name": "Synology System",
    "text": "i18n:monitor64.snmp.system_ok · i18n:monitor64.snmp.psu_ok · i18n:monitor64.snmp.fan_ok"
            " · i18n:monitor64.snmp.model DS920+ · DSM DSM 7.4-90080",
}
VOLUME = {
    "key": "fs:/volume1", "name": "i18n:monitor64.svc.fs?name=%2Fvolume1", "kind": "fs", "state": "ok",
    "category": "fs", "metrics": [_m("used", 51.9, "%", max=17269122629632)],
}
ETH0 = {
    "key": "if:eth0", "name": "eth0 (1 Gbit/s)", "kind": "if", "state": "ok", "category": "network",
    "metrics": [_m("in", 0.04, "Mbit/s"), _m("out", 0.03, "Mbit/s"), _m("util", 0, "%")],
}


def _add_nas(api: FakeNode64Api, *services: dict) -> None:
    api.responses["/api/monitor64/hosts"].append(
        {"uid": NAS, "name": "WS-NAS", "address": "192.0.2.30", "kind": "nas", "state": "ok",
         "problems": 0, "services": 20, "cpu": 1.3, "ram": 13.5,
         "meters": [{"label": "cpu", "value": 1.3}, {"label": "disk", "value": 51.9}]}
    )
    api.responses[NAS_DETAIL] = {
        "host": {"uid": NAS, "name": "WS-NAS", "kind": "nas"}, "state": "ok",
        "services": copy.deepcopy(list(services or (CPU, UPTIME, VOLUME, SYNO, ETH0))),
    }


def test_new_labels_and_hw_parts() -> None:
    assert svc_label(BACKUP_CT) == "Backup ct/150100 (WS-NAS)"
    assert svc_label(UPTIME) == ""
    assert svc_label(SYNO) == "Synology System"
    assert hw_parts(SYNO["text"]) == {"system": "ok", "psu": "ok", "fan": "ok", "model": "DS920+"}
    assert hw_parts("i18n:monitor64.snmp.system_ok · i18n:monitor64.snmp.fan_failed") == {
        "system": "ok", "fan": "failed",
    }
    assert hw_parts(None) == {}


async def test_guest_backups_on_pbs(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    _add_pbs(fake_api, CPU, DATASTORE, GC, BACKUP_CT, BACKUP_VM)
    await _setup(hass, mock_config_entry)
    e = mock_config_entry

    age = hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/backup:WS-NAS/ct/150100_age"))
    assert float(age.state) == 9.51
    assert age.attributes["device_class"] == "duration"
    assert age.attributes["friendly_name"] == "Monitor64 WS-PBS01 Backup ct/150100 (WS-NAS) last run"
    count = hass.states.get(_eid(hass, e, "sensor", f"svc_{PBS}/backup:WS-NAS/vm/200240_count"))
    assert count.state == "14"
    assert count.attributes["friendly_name"] == "Monitor64 WS-PBS01 Backup vm/200240 (WS-NAS) snapshots"
    problem = _eid(hass, e, "binary_sensor", f"svc_{PBS}/backup:WS-NAS/vm/200240_problem")
    assert hass.states.get(problem).state == "off"

    for svc in fake_api.responses[DETAIL]["services"]:
        if svc["key"] == "backup:WS-NAS/vm/200240":
            svc["state"] = "warn"
    await _tick(hass, freezer)
    assert hass.states.get(problem).state == "on"


async def test_nas_uptime_hardware_and_network(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    _add_nas(fake_api)
    await _setup(hass, mock_config_entry)
    e = mock_config_entry

    uptime = hass.states.get(_eid(hass, e, "sensor", f"svc_{NAS}/uptime_uptime"))
    assert uptime.attributes["friendly_name"] == "Monitor64 WS-NAS Uptime"
    assert uptime.attributes["device_class"] == "duration"
    assert float(uptime.state) == pytest.approx(7.5, abs=0.1)  # Tage
    assert _eid(hass, e, "binary_sensor", f"svc_{NAS}/uptime_problem") is None

    hw = hass.states.get(_eid(hass, e, "binary_sensor", f"svc_{NAS}/syno:system_problem"))
    assert hw.state == "off"
    assert hw.attributes["friendly_name"] == "Monitor64 WS-NAS Synology System"
    assert (hw.attributes["system"], hw.attributes["psu"], hw.attributes["fan"]) == ("ok", "ok", "ok")
    assert hw.attributes["model"] == "DS920+"

    nic = hass.states.get(_eid(hass, e, "sensor", f"iface_{NAS}/if:eth0_in"))
    assert nic.state == "0.04"
    assert nic.attributes["friendly_name"] == "Monitor64 WS-NAS eth0 in"


@pytest.mark.parametrize(
    ("uid", "obj"),
    [
        ("svc_uid-pbs/backup:WS-NAS/ct/150100_age", "uid-pbs/backup:WS-NAS/ct/150100"),
        ("svc_uid-pbs/backup:WS-NAS/vm/200240_count", "uid-pbs/backup:WS-NAS/vm/200240"),
        ("svc_uid-nas/uptime_uptime", "uid-nas/uptime"),
        ("svc_uid-nas/syno:system_problem", "uid-nas/syno:system"),
    ],
)
def test_backup_and_system_uids_are_dynamic(uid: str, obj: str) -> None:
    _fam, obj_id = parse_dynamic(uid)
    assert obj_id == obj


# --- USV (NUT) -------------------------------------------------------------------------------

UPS_HOST = "uid-ups"
UPS_DETAIL = f"/api/monitor64/hosts/{UPS_HOST}"
UPS_SVC = {
    "key": "ups:ups", "name": "i18n:monitor64.svc.ups?name=ups (Legrand KEOR PDU 800)", "kind": "ups",
    "state": "ok", "category": "devices", "custom_name": "i18n:monitor64.svc.ups?name=ups (Legrand KEOR PDU 800)",
    "text": "i18n:monitor64.txt.ups_online, i18n:monitor64.txt.ups_charging · i18n:monitor64.txt.charge?v=100"
            " · i18n:monitor64.txt.runtime?v=i18n%3Amonitor64.txt.dur_min%3Fn%3D21"
            " · i18n:monitor64.txt.load_pct?v=40 · i18n:monitor64.txt.input_v?v=236",
    "metrics": [
        _m("on_battery", 0), _m("charge", 100, "%"), _m("runtime", 1260, "s", rule="ups.runtime"),
        _m("load", 40, "%"), _m("input_voltage", 236, "V"),
    ],
}


def _add_ups(api: FakeNode64Api, *services: dict) -> None:
    api.responses["/api/monitor64/hosts"].append(
        {"uid": UPS_HOST, "name": "USV-NUT", "address": "192.0.2.250", "kind": "ups", "state": "ok",
         "problems": 0, "services": 1}
    )
    api.responses[UPS_DETAIL] = {
        "host": {"uid": UPS_HOST, "name": "USV-NUT", "kind": "ups"}, "state": "ok",
        "services": copy.deepcopy(list(services or (UPS_SVC,))),
    }


def test_ups_label_status_and_model() -> None:
    assert svc_label(UPS_SVC) == "ups"
    assert ups_name(UPS_SVC) == ("ups", "Legrand KEOR PDU 800")
    assert ups_name({"key": "ups:eaton", "kind": "ups", "name": "i18n:monitor64.svc.ups?name=eaton"}) == (
        "eaton", None,
    )
    assert svc_label({"key": "ups:apc", "kind": "ups"}) == "apc"
    assert ups_status(UPS_SVC["text"]) == ["online", "charging"]
    assert ups_status("i18n:monitor64.txt.ups_onbatt, i18n:monitor64.txt.ups_lowbatt") == ["onbatt", "lowbatt"]
    assert ups_status(None) == []
    (item,) = storage_services({"services": [UPS_SVC]})
    assert item["group"] == "ups"
    assert item["hw"] == {"status": ["online", "charging"], "model": "Legrand KEOR PDU 800"}


async def test_ups_sensors(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    _add_ups(fake_api)
    await _setup(hass, mock_config_entry)
    e = mock_config_entry

    def state(domain: str, metric: str):  # noqa: ANN202
        return hass.states.get(_eid(hass, e, domain, f"svc_{UPS_HOST}/ups:ups_{metric}"))

    charge = state("sensor", "charge")
    assert charge.state == "100"
    assert charge.attributes["device_class"] == "battery"
    assert charge.attributes["friendly_name"] == "Monitor64 USV-NUT UPS ups charge"
    runtime = state("sensor", "runtime")
    assert runtime.attributes["device_class"] == "duration"
    assert runtime.attributes["unit_of_measurement"] == "min"
    assert float(runtime.state) == 21
    assert state("sensor", "load").state == "40"
    volt = state("sensor", "input_voltage")
    assert volt.state == "236"
    assert volt.attributes["device_class"] == "voltage"
    assert volt.attributes["unit_of_measurement"] == "V"
    assert _eid(hass, e, "sensor", f"svc_{UPS_HOST}/ups:ups_on_battery") is None

    on_batt = state("binary_sensor", "on_battery")
    assert on_batt.state == "off"
    assert on_batt.attributes["friendly_name"] == "Monitor64 USV-NUT UPS ups on battery"
    problem = state("binary_sensor", "problem")
    assert problem.state == "off"
    assert problem.attributes["friendly_name"] == "Monitor64 USV-NUT UPS ups"
    assert problem.attributes["status"] == ["online", "charging"]
    assert problem.attributes["model"] == "Legrand KEOR PDU 800"

    # Strom weg: Batteriebetrieb, Regel ups.on_battery setzt den Dienst auf warn
    svc = fake_api.responses[UPS_DETAIL]["services"][0]
    svc["state"] = "warn"
    svc["text"] = "i18n:monitor64.txt.ups_onbatt · i18n:monitor64.txt.charge?v=93"
    for m in svc["metrics"]:
        if m["name"] == "on_battery":
            m["value"] = 1
        if m["name"] == "charge":
            m["value"] = 93
    await _tick(hass, freezer)
    assert state("binary_sensor", "on_battery").state == "on"
    assert state("binary_sensor", "problem").state == "on"
    assert state("binary_sensor", "problem").attributes["status"] == ["onbatt"]
    assert state("sensor", "charge").state == "93"


async def test_ups_german(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    hass.config.language = "de"
    _add_ups(fake_api)
    await _setup(hass, mock_config_entry)
    e = mock_config_entry

    def name(domain: str, metric: str) -> str:
        return hass.states.get(_eid(hass, e, domain, f"svc_{UPS_HOST}/ups:ups_{metric}")).name

    assert name("sensor", "charge") == "Monitor64 USV-NUT USV ups Ladung"
    assert name("sensor", "runtime") == "Monitor64 USV-NUT USV ups Restlaufzeit"
    assert name("sensor", "input_voltage") == "Monitor64 USV-NUT USV ups Eingangsspannung"
    assert name("binary_sensor", "on_battery") == "Monitor64 USV-NUT USV ups Batteriebetrieb"
    assert name("binary_sensor", "problem") == "Monitor64 USV-NUT USV ups"


@pytest.mark.parametrize(
    ("uid", "obj"),
    [
        ("svc_uid-ups/ups:ups_charge", "uid-ups/ups:ups"),
        ("svc_uid-ups/ups:ups_input_voltage", "uid-ups/ups:ups"),
        ("svc_uid-ups/ups:ups_on_battery", "uid-ups/ups:ups"),
        ("svc_uid-ups/ups:ups_problem", "uid-ups/ups:ups"),
    ],
)
def test_ups_uids_are_dynamic(uid: str, obj: str) -> None:
    _fam, obj_id = parse_dynamic(uid)
    assert obj_id == obj
