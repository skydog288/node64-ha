"""Tests für VPN64: Server, Geräte, Client-Verbindungen, Steuerung und Aufräumen."""

from __future__ import annotations

from datetime import timedelta
import json

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.node64 import async_remove_config_entry_device
from custom_components.node64.api import Node64ApiError
from custom_components.node64.cleanup import MISSES_BEFORE_REMOVAL, parse_dynamic
from custom_components.node64.const import DOMAIN

from .conftest import FakeNode64Api

STATUS = "/api/vpn64/status"
CLIENTS = "/api/vpn64/clients"
UPLINK = "/api/vpn64/uplink"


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


def _state(hass: HomeAssistant, entry: MockConfigEntry, domain: str, uid: str):
    eid = _eid(hass, entry, domain, uid)
    assert eid, f"keine Entität für {domain} / {uid}"
    return hass.states.get(eid)


def _device(hass: HomeAssistant, entry: MockConfigEntry, suffix: str) -> dr.DeviceEntry | None:
    eid = entry.entry_id
    return dr.async_get(hass).async_get_device_by_identifier((DOMAIN, f"{eid}_{suffix}"), eid)


async def test_overview_entities(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    assert _state(hass, e, "sensor", "vpn64_connected").state == "1"
    assert _state(hass, e, "sensor", "vpn64_devices").state == "2"
    ready = _state(hass, e, "binary_sensor", "vpn64_ready")
    assert ready.state == STATE_ON
    assert ready.attributes["checks"]["forward6"] == "warn"
    # "warn" (z. B. kein IPv6-Forwarding) ist kein Problem
    assert _state(hass, e, "binary_sensor", "vpn64_problem").state == STATE_OFF
    uplink = _state(hass, e, "binary_sensor", "vpn64_uplink")
    assert uplink.state == STATE_OFF
    assert uplink.attributes["error"] == "kein Handshake"


async def test_server_device_and_client(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    assert _state(hass, e, "binary_sensor", "vpnsrv_srv1_running").state == STATE_ON
    assert _state(hass, e, "sensor", "vpnsrv_srv1_connected").state == "1"

    connected = _state(hass, e, "binary_sensor", "vpndev_dev1_connected")
    assert connected.state == STATE_ON
    assert connected.attributes["server"] == "Familie"
    assert connected.attributes["access"] == "home"
    assert _state(hass, e, "binary_sensor", "vpndev_dev2_connected").state == STATE_OFF
    assert _state(hass, e, "sensor", "vpndev_dev1_handshake").state == "2026-12-15T19:44:23+00:00"
    rx = _state(hass, e, "sensor", "vpndev_dev1_rx")
    assert rx.attributes["unit_of_measurement"] == "MB"
    assert float(rx.state) == pytest.approx(0.121104)
    assert rx.attributes["state_class"] == "total_increasing"
    way = _state(hass, e, "sensor", "vpndev_dev2_way")
    assert way.state == "both"
    assert way.attributes["options"] == ["direct", "cloud", "both"]
    # Ablauf nur bei Geräten, die ablaufen
    assert _state(hass, e, "sensor", "vpndev_dev1_expires").state == "2027-01-31T00:00:00+00:00"
    assert _eid(hass, e, "sensor", "vpndev_dev2_expires") is None
    assert _state(hass, e, "select", "vpndev_dev2_access").state == "inet"
    assert _state(hass, e, "switch", "vpndev_dev2_switch").state == STATE_OFF

    cli = _state(hass, e, "binary_sensor", "vpncli_cli1_connected")
    assert cli.state == STATE_ON
    assert cli.attributes["networks"] == {"10.20.0.0/16": "on"}

    # Gerätebaum: VPN64 -> Server -> Gerät; Client-Verbindung unter der Node
    server = _device(hass, e, "vpn64_srv_srv1")
    phone = _device(hass, e, "vpndev_dev1")
    assert server is not None and phone is not None
    assert server.name == "VPN64 Familie"
    assert phone.name == "VPN64 Handy"
    assert phone.via_device_id == server.id
    assert phone.configuration_url == "http://192.0.2.15:8080"  # vpn64 steht nicht in der Modulliste der Fixture
    assert _device(hass, e, "vpn64_cli_cli1").name == "VPN64 Büro"


async def test_no_keys_or_peer_addresses_in_states(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    text = json.dumps(
        [s.as_dict() for s in hass.states.async_all() if "vpn" in s.entity_id or "handy" in s.entity_id],
        default=str,
    )
    for secret in ("PUBKEY", "PEERKEY", "OWNKEY", "203.0.113.7", "office.example.org", "gw.example.net"):
        assert secret not in text, secret


async def test_problem_when_server_down(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    fake_api.responses[STATUS]["servers"][0]["running"] = False
    await _tick(hass, freezer)
    problem = _state(hass, mock_config_entry, "binary_sensor", "vpn64_problem")
    assert problem.state == STATE_ON
    assert problem.attributes["problems"] == ["server:Familie"]


async def test_switch_and_select_send_only_changed_field(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    fake_api.calls.clear()
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": _eid(hass, e, "switch", "vpndev_dev1_switch")}, blocking=True
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": _eid(hass, e, "switch", "vpnsrv_srv1_switch")}, blocking=True
    )
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": _eid(hass, e, "switch", "vpncli_cli1_switch")}, blocking=True
    )
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": _eid(hass, e, "select", "vpndev_dev2_access"), "option": "home"}, blocking=True,
    )
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": _eid(hass, e, "select", "vpndev_dev1_access"), "option": "vpn_inet"}, blocking=True,
    )
    writes = [c for c in fake_api.calls if c[0] != "GET"]
    assert writes == [
        ("PUT", "/api/vpn64/devices/dev1", {"enabled": False}),
        ("PUT", "/api/vpn64/servers/srv1", {"enabled": True}),
        ("PUT", "/api/vpn64/clients/cli1", {"enabled": False}),
        ("PUT", "/api/vpn64/devices/dev2", {"access": "home"}),
        ("PUT", "/api/vpn64/devices/dev1", {"access": "vpn_inet"}),
    ]


async def test_write_error_is_translated(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    from homeassistant.exceptions import HomeAssistantError

    await _setup(hass, mock_config_entry)
    fake_api.error = Node64ApiError(403, "geheimer Text der Node")
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "switch", "turn_off",
            {"entity_id": _eid(hass, mock_config_entry, "switch", "vpndev_dev1_switch")}, blocking=True,
        )
    assert err.value.translation_key == "http_error"


async def test_module_off_creates_nothing(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    for path in (STATUS, CLIENTS, UPLINK):
        del fake_api.responses[path]
    await _setup(hass, mock_config_entry)
    uids = [
        ent.unique_id for ent in er.async_entries_for_config_entry(er.async_get(hass), mock_config_entry.entry_id)
    ]
    assert not [u for u in uids if "vpn" in u]


async def test_uplink_not_configured(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    fake_api.responses[UPLINK] = {"configured": False, "connected": False}
    await _setup(hass, mock_config_entry)
    assert _eid(hass, mock_config_entry, "binary_sensor", "vpn64_uplink") is None


async def test_deleted_device_is_removed(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    assert _device(hass, e, "vpndev_dev2") is not None
    devs = fake_api.responses[STATUS]["servers"][0]["devices"]
    fake_api.responses[STATUS]["servers"][0]["devices"] = [d for d in devs if d["uid"] != "dev2"]

    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL - 1)
    assert _eid(hass, e, "binary_sensor", "vpndev_dev2_connected") is not None  # noch nicht
    await _tick(hass, freezer)
    for domain, uid in (("binary_sensor", "connected"), ("sensor", "rx"), ("switch", "switch"), ("select", "access")):
        assert _eid(hass, e, domain, f"vpndev_dev2_{uid}") is None, uid
    assert _device(hass, e, "vpndev_dev2") is None
    assert _eid(hass, e, "binary_sensor", "vpndev_dev1_connected") is not None


async def test_node_error_removes_nothing(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    fake_api.responses[STATUS]["servers"] = []  # leere Liste: nicht verlässlich
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL + 1)
    assert _eid(hass, mock_config_entry, "binary_sensor", "vpndev_dev1_connected") is not None


async def test_remove_device_in_ui_only_when_gone(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    phone = _device(hass, e, "vpndev_dev1")
    assert await async_remove_config_entry_device(hass, e, phone) is False
    devs = fake_api.responses[STATUS]["servers"][0]["devices"]
    fake_api.responses[STATUS]["servers"][0]["devices"] = [d for d in devs if d["uid"] != "dev1"]
    await _tick(hass, freezer)
    assert await async_remove_config_entry_device(hass, e, phone) is True


def test_uids_are_parsed_by_cleanup() -> None:
    fam, obj = parse_dynamic("vpndev_abc123_rx")
    assert (fam.prefix, obj) == ("vpndev_", "abc123")
    fam, obj = parse_dynamic("vpnsrv_990d_switch")
    assert (fam.prefix, obj) == ("vpnsrv_", "990d")
    assert parse_dynamic("vpn64_connected") is None  # feste uid


async def test_diagnostics_hide_keys_and_addresses(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    from custom_components.node64.diagnostics import async_get_config_entry_diagnostics

    await _setup(hass, mock_config_entry)
    hass.config_entries.async_update_entry(mock_config_entry, options={"diagnostic_details": True})
    text = json.dumps(await async_get_config_entry_diagnostics(hass, mock_config_entry), default=str)
    secrets = ("PUBKEY", "PEERKEY", "OWNKEY", "203.0.113.7", "198.51.100.2", "office.example.org", "vpn.example.org")
    for secret in secrets:
        assert secret not in text, secret


async def test_german_names(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    hass.config.language = "de"
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    assert _state(hass, e, "binary_sensor", "vpndev_dev1_connected").name == "VPN64 Handy Verbunden"
    assert _state(hass, e, "switch", "vpndev_dev1_switch").name == "VPN64 Handy Zugang erlaubt"
    assert _state(hass, e, "sensor", "vpn64_connected").name == "Node64 192.0.2.15 VPN64 Verbundene VPN-Geräte"
