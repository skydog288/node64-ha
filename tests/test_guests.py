"""Tests für Monitor64-Gäste: VMs, LXCs und Docker-Container als eigene Geräte."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.node64 import async_remove_config_entry_device
from custom_components.node64.api import Node64ApiError
from custom_components.node64.cleanup import MISSES_BEFORE_REMOVAL, parse_dynamic
from custom_components.node64.const import (
    CONF_MONITOR_CONTAINERS,
    CONF_MONITOR_GUESTS,
    CONF_MONITOR_STORAGE,
    DOMAIN,
    FAILURES_BEFORE_STALE,
)

from .conftest import ENTRY_DATA, FakeNode64Api

DETAIL = "/api/monitor64/hosts/uid-srv"
VM = "uid-srv/vm:101"
LXC = "uid-srv/ct:105"
CTR = "uid-srv/ctr:nginx"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, times: int = 1) -> None:
    for _ in range(times):
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


def _entry(**options: bool) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN, title="Node64 192.0.2.15", unique_id="192.0.2.15:8080",
        data=dict(ENTRY_DATA), options=options,
    )


def _eid(hass: HomeAssistant, entry: MockConfigEntry, domain: str, uid: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{uid}")


def _device(hass: HomeAssistant, entry: MockConfigEntry, suffix: str) -> dr.DeviceEntry | None:
    eid = entry.entry_id
    return dr.async_get(hass).async_get_device_by_identifier((DOMAIN, f"{eid}_{suffix}"), eid)


async def test_vm_and_lxc_become_devices_below_host(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry

    host = _device(hass, e, "monitor64_uid-srv")
    vm = _device(hass, e, f"guest_{VM}")
    lxc = _device(hass, e, f"guest_{LXC}")
    assert host and vm and lxc
    assert vm.via_device_id == host.id
    assert lxc.via_device_id == host.id
    assert vm.name == "web (VM 101)"
    assert vm.model == "Monitor64 VM"
    # Name "i18n:…" der Node wird nicht übernommen, custom_name gewinnt
    assert lxc.name == "pihole (CT 105)"
    assert lxc.model == "Monitor64 LXC"

    # Docker-Container sind standardmäßig aus
    assert _device(hass, e, f"guest_{CTR}") is None
    assert _eid(hass, e, "sensor", f"guest_{CTR}_cpu") is None

    assert hass.states.get(_eid(hass, e, "sensor", f"guest_{VM}_cpu")).state == "3.2"
    assert hass.states.get(_eid(hass, e, "sensor", f"guest_{VM}_mem")).state == "25.5"
    assert hass.states.get(_eid(hass, e, "sensor", f"guest_{VM}_net_in")).state == "0.01"
    state = hass.states.get(_eid(hass, e, "sensor", f"guest_{VM}_state"))
    assert state.state == "ok"
    assert state.attributes["kind"] == "vm"
    assert state.attributes["vanished"] is False
    assert hass.states.get(_eid(hass, e, "binary_sensor", f"guest_{VM}_running")).state == "on"
    assert hass.states.get(_eid(hass, e, "binary_sensor", f"guest_{LXC}_running")).state == "off"

    # Selten gebrauchte Werte gibt es, aber deaktiviert
    mem_used = er.async_get(hass).async_get(_eid(hass, e, "sensor", f"guest_{VM}_mem_used"))
    assert mem_used.disabled_by is er.RegistryEntryDisabler.INTEGRATION

    # Gewöhnliche Dienste (CPU, Netzwerkkarte) werden keine Gäste
    assert _device(hass, e, "guest_uid-srv/cpu") is None
    # Messwerte, die die LXC nicht liefert, werden nicht angelegt
    assert _eid(hass, e, "sensor", f"guest_{LXC}_net_in") is None


async def test_docker_containers_with_option(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = _entry(**{CONF_MONITOR_CONTAINERS: True})
    await _setup(hass, entry)

    ctr = _device(hass, entry, f"guest_{CTR}")
    assert ctr is not None
    assert ctr.model == "Monitor64 Docker-Container"
    assert hass.states.get(_eid(hass, entry, "sensor", f"guest_{CTR}_cpu")).state == "0.1"
    assert _eid(hass, entry, "sensor", f"guest_{CTR}_restarts")
    # Einheit passt nicht zur erwarteten (kbit/s statt Mbit/s) -> kein Sensor
    assert _eid(hass, entry, "sensor", f"guest_{CTR}_net_in") is None


async def test_guests_off_polls_only_proxmox(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = _entry(**{CONF_MONITOR_GUESTS: False, CONF_MONITOR_CONTAINERS: False, CONF_MONITOR_STORAGE: False})
    await _setup(hass, entry)

    # Ohne Gäste und Speicher nur noch der Proxmox-Host (Netzwerk-Schnittstellen), kein Prüflauf über alle Hosts
    assert [p for _m, p, _j in fake_api.calls if p.startswith("/api/monitor64/hosts/")] == [DETAIL]
    assert _eid(hass, entry, "sensor", "iface_uid-srv/if:nic0_in")
    assert _device(hass, entry, f"guest_{VM}") is None
    assert _eid(hass, entry, "sensor", f"guest_{VM}_cpu") is None


async def test_only_guest_hosts_polled_after_probe(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    # Erster Abruf prüft alle Hosts (uids werden URL-kodiert)
    probed = {p for _m, p, _j in fake_api.calls if p.startswith("/api/monitor64/hosts/")}
    assert probed == {DETAIL, "/api/monitor64/hosts/uid-gw-snmp", "/api/monitor64/hosts/uid-gw-unifi"}

    fake_api.calls.clear()
    await _tick(hass, freezer)
    polled = [p for _m, p, _j in fake_api.calls if p.startswith("/api/monitor64/hosts/")]
    assert polled == [DETAIL]


async def test_values_follow_updates(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    vm = next(s for s in fake_api.responses[DETAIL]["services"] if s["key"] == "vm:101")
    next(m for m in vm["metrics"] if m["name"] == "cpu")["value"] = 55.5
    next(m for m in vm["metrics"] if m["name"] == "running")["value"] = 0
    await _tick(hass, freezer)

    e = mock_config_entry
    assert hass.states.get(_eid(hass, e, "sensor", f"guest_{VM}_cpu")).state == "55.5"
    assert hass.states.get(_eid(hass, e, "binary_sensor", f"guest_{VM}_running")).state == "off"


async def test_detail_error_keeps_last_values(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    original = fake_api.request

    async def failing(method: str, path: str, json=None, text: bool = False):
        if path == DETAIL:
            raise Node64ApiError(500, "kaputt")
        return await original(method, path, json=json, text=text)

    fake_api.request = failing
    await _tick(hass, freezer, FAILURES_BEFORE_STALE - 1)

    entity_id = _eid(hass, mock_config_entry, "sensor", f"guest_{VM}_cpu")
    assert entity_id
    assert hass.states.get(entity_id).state == "3.2"
    assert "monitor_host_detail:uid-srv" in mock_config_entry.runtime_data.errors

    # Danach gilt der Wert als veraltet; die Entität bleibt aber bestehen
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL + 2)
    assert _eid(hass, mock_config_entry, "sensor", f"guest_{VM}_cpu") == entity_id
    assert hass.states.get(entity_id).state == "unavailable"


async def test_deleted_guest_removed_after_grace_period(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    detail = fake_api.responses[DETAIL]
    detail["services"] = [s for s in detail["services"] if s["key"] != "vm:101"]

    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL - 1)
    assert _eid(hass, e, "sensor", f"guest_{VM}_cpu")  # noch Schonfrist

    await _tick(hass, freezer)
    assert _eid(hass, e, "sensor", f"guest_{VM}_cpu") is None
    assert _eid(hass, e, "binary_sensor", f"guest_{VM}_running") is None
    assert _device(hass, e, f"guest_{VM}") is None
    # LXC und Host bleiben
    assert _eid(hass, e, "sensor", f"guest_{LXC}_cpu")
    assert _device(hass, e, "monitor64_uid-srv")


async def test_disabling_option_removes_guests(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    assert _eid(hass, e, "sensor", f"guest_{VM}_cpu")

    hass.config_entries.async_update_entry(e, options={CONF_MONITOR_GUESTS: False})
    await hass.async_block_till_done()
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL)

    assert _eid(hass, e, "sensor", f"guest_{VM}_cpu") is None
    assert _device(hass, e, f"guest_{VM}") is None


async def test_remove_guest_device_in_ui(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    eid = mock_config_entry.entry_id
    present = _device(hass, mock_config_entry, f"guest_{VM}")
    gone = dr.async_get(hass).async_get_or_create(
        config_entry_id=eid, identifiers={(DOMAIN, f"{eid}_guest_uid-srv/vm:999")}, name="alt (VM 999)"
    )
    assert await async_remove_config_entry_device(hass, mock_config_entry, gone) is True
    assert await async_remove_config_entry_device(hass, mock_config_entry, present) is False


@pytest.mark.parametrize(
    ("uid", "expected"),
    [
        ("guest_uid-srv/vm:101_cpu", "uid-srv/vm:101"),
        ("guest_aBc_dEf/ctr:my_app_mem_used", "aBc_dEf/ctr:my_app"),
        ("guest_aBc/ctr:x_state", "aBc/ctr:x"),
        ("guest_aBc/ctr:x_running", "aBc/ctr:x"),
        ("guest_aBc/ctr:x_unbekannt", None),
    ],
)
def test_parse_guest_uid(uid: str, expected: str | None) -> None:
    parsed = parse_dynamic(uid)
    assert (None if parsed is None else parsed[1]) == expected
    if parsed:
        assert parsed[0].prefix == "guest_"


# --- Netzwerk-Schnittstellen des Proxmox-Hosts ---------------------------

NIC = "uid-srv/if:nic0"


async def test_interfaces_on_host_device(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    ent_reg = er.async_get(hass)
    host = _device(hass, e, "monitor64_uid-srv")

    nic_in = _eid(hass, e, "sensor", f"iface_{NIC}_in")
    assert nic_in
    assert ent_reg.async_get(nic_in).device_id == host.id
    state = hass.states.get(nic_in)
    assert state.state == "12.34"
    assert state.attributes["unit_of_measurement"] == "Mbit/s"
    # Name ohne Geschwindigkeit: "nic0 (1 Gbit/s)" -> "nic0"
    assert state.attributes["friendly_name"].endswith("nic0 in")
    assert hass.states.get(_eid(hass, e, "sensor", f"iface_{NIC}_out")).state == "1.5"
    assert hass.states.get(_eid(hass, e, "sensor", "iface_uid-srv/if:vmbr0_in")).state == "0.06"

    # Auslastung gibt es, aber deaktiviert; vmbr0 liefert keine Auslastung
    util = ent_reg.async_get(_eid(hass, e, "sensor", f"iface_{NIC}_util"))
    assert util.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert _eid(hass, e, "sensor", "iface_uid-srv/if:vmbr0_util") is None
    # Fehlerquote usw. werden keine Sensoren
    assert _eid(hass, e, "sensor", f"iface_{NIC}_errrate") is None


async def test_interfaces_only_for_proxmox(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    # Ein Switch mit Schnittstellen bekommt keine Sensoren, auch nicht nach dem Prüflauf
    fake_api.responses["/api/monitor64/hosts/uid-gw-snmp"] = {
        "services": [{"key": "if:Port1", "name": "Port1", "kind": "if",
                      "metrics": [{"name": "in", "value": 1, "unit": "Mbit/s"}]}]
    }
    await _setup(hass, mock_config_entry)
    await _tick(hass, freezer)
    assert _eid(hass, mock_config_entry, "sensor", "iface_uid-gw-snmp/if:Port1_in") is None


async def test_deleted_interface_removed_after_grace_period(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    detail = fake_api.responses[DETAIL]
    detail["services"] = [s for s in detail["services"] if s["key"] != "if:nic0"]

    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL - 1)
    assert _eid(hass, e, "sensor", f"iface_{NIC}_in")
    await _tick(hass, freezer)
    assert _eid(hass, e, "sensor", f"iface_{NIC}_in") is None
    assert _eid(hass, e, "sensor", "iface_uid-srv/if:vmbr0_in")
    assert _device(hass, e, "monitor64_uid-srv")


@pytest.mark.parametrize(
    ("uid", "expected"),
    [
        ("iface_uid-srv/if:nic0_in", "uid-srv/if:nic0"),
        ("iface_a_b/if:br_in_out", "a_b/if:br_in"),
        ("iface_a/if:x_util", "a/if:x"),
        ("iface_a/if:x_errors", None),
    ],
)
def test_parse_iface_uid(uid: str, expected: str | None) -> None:
    parsed = parse_dynamic(uid)
    assert (None if parsed is None else parsed[1]) == expected


async def test_deleted_proxmox_host_removes_guests_and_interfaces(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    fake_api.responses["/api/monitor64/hosts"] = [
        h for h in fake_api.responses["/api/monitor64/hosts"] if h["uid"] != "uid-srv"
    ]
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL)

    assert _eid(hass, e, "sensor", f"iface_{NIC}_in") is None
    assert _eid(hass, e, "sensor", f"guest_{VM}_cpu") is None
    assert _device(hass, e, f"guest_{VM}") is None
    assert _device(hass, e, "monitor64_uid-srv") is None


async def test_no_deprecated_via_device(
    hass: HomeAssistant, fake_api: FakeNode64Api, caplog: pytest.LogCaptureFixture
) -> None:
    """Untergeräte verweisen per via_device_id auf ihr Elterngerät (via_device endet mit HA 2027.8)."""
    with caplog.at_level("WARNING", logger="homeassistant.helpers.frame"):
        await _setup(hass, _entry(**{CONF_MONITOR_GUESTS: True, CONF_MONITOR_CONTAINERS: True}))
    assert "via_device" not in caplog.text


async def test_vanished_guest_is_marked(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Ab Node64 1.7.21 steht ein verschwundener Gast mit "warn" und ``vanished`` in der Liste, das Gerät bleibt."""
    await _setup(hass, mock_config_entry)
    vm = next(s for s in fake_api.responses[DETAIL]["services"] if s["key"] == "vm:101")
    vm.update(state="warn", vanished=True, metrics=[])
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL + 1)

    state = hass.states.get(_eid(hass, mock_config_entry, "sensor", f"guest_{VM}_state"))
    assert state.state == "warn"
    assert state.attributes["vanished"] is True
    assert _device(hass, mock_config_entry, f"guest_{VM}") is not None
