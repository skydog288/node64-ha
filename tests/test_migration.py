"""Tests für den Übergang von 0.1.0: entity_ids müssen erhalten bleiben."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.node64.const import DOMAIN

from .conftest import ENTRY_DATA, FakeNode64Api


def _old_entry(minor_version: int = 1) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Node64 192.0.2.15",
        unique_id="192.0.2.15:8080",
        data=dict(ENTRY_DATA),
        version=1,
        minor_version=minor_version,
    )


def _register(
    reg: er.EntityRegistry,
    entry: MockConfigEntry,
    domain: str,
    uid: str,
    object_id: str,
    disabled_by: er.RegistryEntryDisabler | None = None,
    device_id: str | None = None,
) -> str:
    return reg.async_get_or_create(
        domain, DOMAIN, f"{entry.entry_id}_{uid}",
        config_entry=entry, suggested_object_id=object_id, disabled_by=disabled_by, device_id=device_id,
    ).entity_id


async def test_reenable_fixed_list(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = _old_entry()
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    integration, user = er.RegistryEntryDisabler.INTEGRATION, er.RegistryEntryDisabler.USER

    clients = _register(reg, entry, "sensor", "dns64_summary:summary.clients", "dns_clients", integration)
    by_user = _register(reg, entry, "sensor", "dns64_summary:summary.total", "dns_total", user)
    not_listed = _register(reg, entry, "sensor", "metric:go_goroutines|", "go", integration)
    off_by_default = _register(reg, entry, "sensor", "dns64_summary:uptimeSeconds", "dns_up", integration)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.minor_version == 3
    assert reg.async_get(clients).disabled_by is None
    assert reg.async_get(by_user).disabled_by is user  # Wahl des Benutzers bleibt
    assert reg.async_get(not_listed) is None  # Altlast, in 1.3 entfernt
    assert reg.async_get(off_by_default).disabled_by is integration
    assert hass.states.get(clients).state == "33"


async def test_current_entry_is_not_migrated_again(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = _old_entry(minor_version=2)
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    clients = _register(
        reg, entry, "sensor", "dns64_summary:summary.clients", "dns_clients", er.RegistryEntryDisabler.INTEGRATION
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert reg.async_get(clients).disabled


async def test_monitor_hosts_name_to_uid(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    # "NAS" und "NAS_Docker": Präfix-Falle; zwei "Gateway": der erste gewinnt (wie in 0.1.0)
    fake_api.responses["/api/monitor64/hosts"] = [
        {"uid": "uid-gw-snmp", "name": "Gateway", "kind": "snmp", "state": "ok", "cpu": 30.0},
        {"uid": "uid-gw-unifi", "name": "Gateway", "kind": "unifi", "state": "warn"},
        {"uid": "uid-nas", "name": "NAS", "kind": "linux-agent", "state": "ok", "cpu": 47.0},
        {"uid": "uid-docker", "name": "NAS_Docker", "kind": "docker", "state": "warn", "services": 36},
    ]
    entry = _old_entry(minor_version=2)
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    eid = entry.entry_id

    old_dev = dev_reg.async_get_or_create(
        config_entry_id=eid, identifiers={(DOMAIN, f"{eid}_monitor64_Gateway")}, name="Monitor64 Gateway"
    )
    gw_cpu = _register(reg, entry, "sensor", "host_Gateway_cpu", "node64_monitor64_gateway_cpu", device_id=old_dev.id)
    gw_problem = _register(
        reg, entry, "binary_sensor", "host_Gateway_problem", "node64_monitor64_gateway_problem", device_id=old_dev.id
    )
    nas_cpu = _register(reg, entry, "sensor", "host_NAS_cpu", "node64_monitor64_nas_cpu")
    docker_services = _register(
        reg, entry, "sensor", "host_NAS_Docker_services", "node64_monitor64_nas_docker_services"
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert reg.async_get(gw_cpu).unique_id == f"{eid}_host_uid-gw-snmp_cpu"
    assert reg.async_get(gw_problem).unique_id == f"{eid}_host_uid-gw-snmp_problem"
    assert reg.async_get(nas_cpu).unique_id == f"{eid}_host_uid-nas_cpu"
    assert reg.async_get(docker_services).unique_id == f"{eid}_host_uid-docker_services"

    # Gleiche entity_ids, jetzt mit Werten
    assert hass.states.get("sensor.node64_monitor64_gateway_cpu").state == "30.0"
    assert hass.states.get("sensor.node64_monitor64_nas_docker_services").state == "36"
    # Keine Doppelgänger mit _2
    assert hass.states.get("sensor.node64_monitor64_gateway_cpu_2") is None

    # Das alte Gerät wurde umgeschlüsselt, nicht neu angelegt
    dev = dev_reg.async_get(old_dev.id)
    assert (DOMAIN, f"{eid}_monitor64_uid-gw-snmp") in dev.identifiers
    assert dev.name == "Monitor64 Gateway (snmp)"
    assert reg.async_get(gw_cpu).device_id == old_dev.id


async def test_monitor_host_migration_is_idempotent(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = _old_entry(minor_version=2)
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    cpu = _register(reg, entry, "sensor", "host_Gateway_cpu", "node64_monitor64_gateway_cpu")

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert reg.async_get(cpu).unique_id == f"{entry.entry_id}_host_uid-gw-snmp_cpu"


async def test_existing_entities_keep_their_unit(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    """Dashboards rechnen mit Bytes/Sekunden: bestehende Entitäten dürfen nicht auf GB/Tage springen."""
    entry = _old_entry(minor_version=2)
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    disk = _register(reg, entry, "sensor", "metric:node64_data_disk_free_bytes|", "disk_free")
    uptime = _register(reg, entry, "sensor", "metric:node64_uptime_seconds|", "uptime")

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(disk).attributes["unit_of_measurement"] == "B"
    assert float(hass.states.get(disk).state) == 558831841280.0
    assert hass.states.get(uptime).attributes["unit_of_measurement"] == "s"
