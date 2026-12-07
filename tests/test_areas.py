"""Tests für die Option "Neue Geräte übernehmen Bereich und Labels"."""

from __future__ import annotations

import copy
from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, label_registry as lr
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.node64.areas import apply_inherited
from custom_components.node64.const import CONF_INHERIT_AREA, DOMAIN

from .conftest import ENTRY_DATA, FakeNode64Api

HOST = "uid-srv"
DETAIL = f"/api/monitor64/hosts/{HOST}"


def _entry(inherit: bool) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Node64 192.0.2.15",
        unique_id="NodeIdForTests000000000000000000",
        data=dict(ENTRY_DATA),
        options={CONF_INHERIT_AREA: inherit},
        minor_version=3,
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def _device(hass: HomeAssistant, entry: MockConfigEntry, ident: str) -> dr.DeviceEntry:
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, f"{entry.entry_id}_{ident}"), entry.entry_id)
    assert device is not None, ident
    return device


def _add_guest(api: FakeNode64Api, key: str = "vm:200", name: str = "neu (VM 200)") -> None:
    services = api.responses[DETAIL]["services"]
    vm = copy.deepcopy(next(s for s in services if s["key"] == "vm:101"))
    vm.update(key=key, name=name)
    services.append(vm)


def _add_host(api: FakeNode64Api, uid: str = "uid-neu") -> None:
    api.responses["/api/monitor64/hosts"].append(
        {"uid": uid, "name": "Neuer Host", "address": "192.0.2.9", "kind": "snmp", "state": "ok", "cpu": 1.0}
    )


async def test_new_guest_inherits_from_host(
    hass: HomeAssistant, fake_api: FakeNode64Api, freezer: FrozenDateTimeFactory
) -> None:
    entry = _entry(inherit=True)
    await _setup(hass, entry)
    dev_reg = dr.async_get(hass)
    keller = ar.async_get(hass).async_get_or_create("Keller")
    proxmox = lr.async_get(hass).async_create("Proxmox")
    host = _device(hass, entry, f"monitor64_{HOST}")
    dev_reg.async_update_device(host.id, area_id=keller.id, labels={proxmox.label_id})

    _add_guest(fake_api)
    await _tick(hass, freezer)

    guest = _device(hass, entry, f"guest_{HOST}/vm:200")
    assert guest.area_id == keller.id
    assert guest.labels == {proxmox.label_id}


async def test_area_from_node_labels_from_host(
    hass: HomeAssistant, fake_api: FakeNode64Api, freezer: FrozenDateTimeFactory
) -> None:
    """Bereich und Labels kommen jeweils vom nächsten Gerät darüber, das welche hat."""
    entry = _entry(inherit=True)
    await _setup(hass, entry)
    dev_reg = dr.async_get(hass)
    buero = ar.async_get(hass).async_get_or_create("Büro")
    vm_label = lr.async_get(hass).async_create("VMs")
    node = dev_reg.async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    dev_reg.async_update_device(node.id, area_id=buero.id)
    dev_reg.async_update_device(_device(hass, entry, f"monitor64_{HOST}").id, labels={vm_label.label_id})

    _add_guest(fake_api)
    await _tick(hass, freezer)

    guest = _device(hass, entry, f"guest_{HOST}/vm:200")
    assert guest.area_id == buero.id
    assert guest.labels == {vm_label.label_id}


async def test_new_host_inherits_from_node(
    hass: HomeAssistant, fake_api: FakeNode64Api, freezer: FrozenDateTimeFactory
) -> None:
    entry = _entry(inherit=True)
    await _setup(hass, entry)
    dev_reg = dr.async_get(hass)
    keller = ar.async_get(hass).async_get_or_create("Keller")
    node = dev_reg.async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    dev_reg.async_update_device(node.id, area_id=keller.id)

    _add_host(fake_api)
    await _tick(hass, freezer)

    assert _device(hass, entry, "monitor64_uid-neu").area_id == keller.id


async def test_existing_devices_untouched(
    hass: HomeAssistant, fake_api: FakeNode64Api, freezer: FrozenDateTimeFactory
) -> None:
    """Nur neue Geräte: bestehende Gäste ohne Bereich bleiben ohne."""
    entry = _entry(inherit=True)
    await _setup(hass, entry)
    dev_reg = dr.async_get(hass)
    keller = ar.async_get(hass).async_get_or_create("Keller")
    dev_reg.async_update_device(_device(hass, entry, f"monitor64_{HOST}").id, area_id=keller.id)

    await _tick(hass, freezer)
    assert _device(hass, entry, f"guest_{HOST}/vm:101").area_id is None


async def test_option_off(hass: HomeAssistant, fake_api: FakeNode64Api, freezer: FrozenDateTimeFactory) -> None:
    entry = _entry(inherit=False)
    await _setup(hass, entry)
    keller = ar.async_get(hass).async_get_or_create("Keller")
    dr.async_get(hass).async_update_device(_device(hass, entry, f"monitor64_{HOST}").id, area_id=keller.id)

    _add_guest(fake_api)
    await _tick(hass, freezer)
    assert _device(hass, entry, f"guest_{HOST}/vm:200").area_id is None


async def test_own_values_are_kept(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    """Hat das Gerät schon Bereich und Labels, ändert sich nichts."""
    entry = _entry(inherit=True)
    await _setup(hass, entry)
    dev_reg = dr.async_get(hass)
    areas, labels = ar.async_get(hass), lr.async_get(hass)
    keller, garage = areas.async_get_or_create("Keller"), areas.async_get_or_create("Garage")
    a, b = labels.async_create("A"), labels.async_create("B")
    dev_reg.async_update_device(_device(hass, entry, f"monitor64_{HOST}").id, area_id=keller.id, labels={a.label_id})
    guest = _device(hass, entry, f"guest_{HOST}/vm:101")
    dev_reg.async_update_device(guest.id, area_id=garage.id, labels={b.label_id})

    assert apply_inherited(hass, entry, guest.id) is False
    guest = dev_reg.async_get(guest.id)
    assert (guest.area_id, guest.labels) == (garage.id, {b.label_id})


async def test_other_integrations_devices_ignored(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = _entry(inherit=True)
    await _setup(hass, entry)
    other = MockConfigEntry(domain="other")
    other.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    keller = ar.async_get(hass).async_get_or_create("Keller")
    host = _device(hass, entry, f"monitor64_{HOST}")
    dev_reg.async_update_device(host.id, area_id=keller.id)

    foreign = dev_reg.async_get_or_create(
        config_entry_id=other.entry_id, identifiers={("other", "x")}, via_device_id=host.id
    )
    await hass.async_block_till_done()
    assert dev_reg.async_get(foreign.id).area_id is None
