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
from custom_components.node64.const import CONF_MONITOR_STORAGE, DOMAIN
from custom_components.node64.storage import read_metric, storage_services, svc_label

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
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL + 1)
    assert _eid(hass, mock_config_entry, "sensor", f"svc_{PBS}/ds:WS-NAS_used") == used
    assert float(hass.states.get(used).state) == 51.9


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
