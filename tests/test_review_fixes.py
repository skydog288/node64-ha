"""Regressionstests für die Befunde aus dem Code-Review (Dezember 2026)."""

from __future__ import annotations

from datetime import timedelta
import logging

from freezegun.api import FrozenDateTimeFactory
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.node64 import async_remove_config_entry_device
from custom_components.node64.cleanup import MISSES_BEFORE_REMOVAL
from custom_components.node64.const import CONF_API_KEY, DOMAIN
from custom_components.node64.services import clean_path

from .conftest import ENTRY_DATA, FakeNode64Api, Node64ConnectionError

NODE_ID = "NodeIdForTests000000000000000000"
LISTENER_WARNING = "has an update listener"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, times: int = 1) -> None:
    for _ in range(times):
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


def _entity_id(hass: HomeAssistant, entry: MockConfigEntry, domain: str, uid: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{uid}")


def _node_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN, title="Node64 192.0.2.15", unique_id=NODE_ID, data=dict(ENTRY_DATA), minor_version=3
    )


# --- 1. Kein Update-Listener: Reauth, Reconfigure und Zeroconf laden genau einmal neu ---------


async def test_no_update_listener(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = _node_entry()
    await _setup(hass, entry)
    assert entry.update_listeners == []


async def test_reauth_without_listener_warning(
    hass: HomeAssistant, fake_api: FakeNode64Api, caplog: pytest.LogCaptureFixture
) -> None:
    entry = _node_entry()
    await _setup(hass, entry)
    result = await entry.start_reauth_flow(hass)
    with caplog.at_level(logging.WARNING):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "node64_neu"})
        await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.state is ConfigEntryState.LOADED
    assert LISTENER_WARNING not in caplog.text


async def test_reconfigure_without_listener_warning(
    hass: HomeAssistant, fake_api: FakeNode64Api, caplog: pytest.LogCaptureFixture
) -> None:
    entry = _node_entry()
    await _setup(hass, entry)
    result = await entry.start_reconfigure_flow(hass)
    with caplog.at_level(logging.WARNING):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "192.0.2.99", "port": 8080, "api_key": "", "ssl": False, "verify_ssl": False}
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.state is ConfigEntryState.LOADED
    assert LISTENER_WARNING not in caplog.text


async def test_zeroconf_ignores_address_change_without_listener_warning(
    hass: HomeAssistant, fake_api: FakeNode64Api, caplog: pytest.LogCaptureFixture
) -> None:
    entry = _node_entry()
    await _setup(hass, entry)
    import ipaddress  # noqa: PLC0415

    info = ZeroconfServiceInfo(
        ip_address=ipaddress.ip_address("192.0.2.77"),
        ip_addresses=[ipaddress.ip_address("192.0.2.77")],
        hostname="node64.local.",
        name="Node64._node64._tcp.local.",
        port=8080,
        type="_node64._tcp.local.",
        properties={"id": NODE_ID},
    )
    with caplog.at_level(logging.WARNING):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert entry.data["host"] == "192.0.2.15"
    assert LISTENER_WARNING not in caplog.text


# --- 2. Kodierte Umwege aus /api/ heraus ------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    ["/api/%2e%2e/login", "/api/%2E%2E/%2E%2E/x", "/api/x/%2e%2e/%2e%2e/admin", "/api/%2e%2e%2flogin", "/api%5c..%5cx"],
)
def test_clean_path_rejects_encoded_traversal(path: str) -> None:
    with pytest.raises(ServiceValidationError):
        clean_path(path)


# --- 3. Gerät löschen, wenn der Eintrag nicht geladen ist ---------------------------------------


async def test_remove_device_when_not_loaded(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    fake_api.error = Node64ConnectionError("weg")
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY

    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mock_config_entry.entry_id, identifiers={(DOMAIN, f"{mock_config_entry.entry_id}_monitor64_x")}
    )
    assert await async_remove_config_entry_device(hass, mock_config_entry, device) is False


async def test_removed_host_device_comes_back(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Von Hand gelöschtes Host-Gerät: kehrt der Host zurück, entstehen seine Entitäten neu."""
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    hosts = fake_api.responses["/api/monitor64/hosts"]
    host_list = hosts["hosts"] if isinstance(hosts, dict) else hosts
    host = host_list.pop(0)
    uid = host.get("uid") or host.get("id")
    await _tick(hass, freezer)

    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device_by_identifier((DOMAIN, f"{e.entry_id}_monitor64_{uid}"), e.entry_id)
    assert device is not None
    assert await async_remove_config_entry_device(hass, e, device) is True
    dev_reg.async_remove_device(device.id)
    await hass.async_block_till_done()
    assert _entity_id(hass, e, "sensor", f"host_{uid}_state") is None

    host_list.insert(0, host)
    await _tick(hass, freezer)
    assert _entity_id(hass, e, "sensor", f"host_{uid}_state") is not None


# --- 4. Ablaufdatum unter anderem Feldnamen ---------------------------------------------------


async def test_cert_expires_with_not_after_camel_case(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    fake_api.responses["/api/certs"] = [{"id": 7, "names": ["x.example.org"], "notAfter": "2027-06-01T00:00:00Z"}]
    await _setup(hass, mock_config_entry)
    state = hass.states.get(_entity_id(hass, mock_config_entry, "sensor", "cert_7_expires"))
    assert state is not None
    assert state.state.startswith("2027-06-01T00:00:00")


# --- 5. Module mit zusätzlicher "id" ----------------------------------------------------------


async def test_modules_with_id_field(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    for i, mod in enumerate(fake_api.responses["/api/modules"]):
        mod["id"] = f"mod-{i}"
    await _setup(hass, mock_config_entry)
    e = mock_config_entry

    running = _entity_id(hass, e, "binary_sensor", "module_dns64_running")
    switch = _entity_id(hass, e, "switch", "module_dns64_switch")
    assert hass.states.get(running).state == STATE_ON
    assert hass.states.get(switch).state == STATE_ON
    assert hass.states.get(_entity_id(hass, e, "switch", "module_honeypot_switch")).state == STATE_OFF

    # Das Aufräumen darf die Module nicht für gelöscht halten
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL + 1)
    assert _entity_id(hass, e, "binary_sensor", "module_dns64_running") == running
    assert hass.states.get(running).state not in (STATE_UNKNOWN,)


async def test_button_paths_are_quoted(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    fake_api.responses["/api/certs"].append(
        {"id": "a/b c", "names": ["y.example.org"], "not_after": "2027-06-01T00:00:00Z"}
    )
    await _setup(hass, mock_config_entry)
    button = _entity_id(hass, mock_config_entry, "button", "cert_a/b c_renew")
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    assert ("POST", "/api/certs/a%2Fb%20c/renew") in [(m, p) for m, p, _ in fake_api.calls]
