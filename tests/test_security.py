"""P5: TLS, strict read-only, diagnostic minimization and dashboard authorization."""
from __future__ import annotations

import json

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.node64.api import Node64Api, Node64ReadOnlyError, Node64TLSError
from custom_components.node64.const import CONF_ADMIN_ONLY_CARDS, CONF_ALLOW_WRITE, CONF_READ_ONLY, DOMAIN
from custom_components.node64.diagnostics import async_get_config_entry_diagnostics, redact_detail
from custom_components.node64.security import valid_host
from custom_components.node64.services import clean_path
from custom_components.node64.wargames import _safe_event, _safe_status

from .conftest import FakeNode64Api


@pytest.mark.parametrize("host", ["node64.local", "192.0.2.15", "2001:db8::1", "localhost"])
def test_valid_host(host) -> None:
    assert valid_host(host)


@pytest.mark.parametrize("host", ["https://node64", "foo@evil.invalid", "host/other", "host:80", "host\n", "", "-host"])
def test_invalid_host(host) -> None:
    assert not valid_host(host)


@pytest.mark.parametrize("path", ["/api/%252e%252e/login", "/api/foo#fragment", "/api/foo%0A", "/api/\nfoo"])
def test_path_rejected(path) -> None:
    with pytest.raises(ServiceValidationError):
        clean_path(path)


async def test_read_only_client_blocks_writes_and_push(hass: HomeAssistant, aioclient_mock) -> None:
    api = Node64Api(async_get_clientsession(hass), "192.0.2.15", 8080, "test_key", read_only=True)
    for method, route in (("POST", "/api/modules/a/enable"), ("PUT", "/api/vpn64/devices/a"),
                          ("DELETE", "/api/dns64/pause"), ("GET", "/api/push/sensitive")):
        with pytest.raises(Node64ReadOnlyError):
            await api.request(method, route)
    assert aioclient_mock.call_count == 0
    aioclient_mock.get(f"{api.base_url}/api/status", json={"ok": True})
    assert await api.get("/api/status") == {"ok": True}


async def test_tls_failure_no_insecure_retry(hass: HomeAssistant, aioclient_mock) -> None:
    api = Node64Api(async_get_clientsession(hass), "192.0.2.15", 8080, "test_key", ssl=True)
    aioclient_mock.get(f"{api.base_url}/api/status", exc=aiohttp.ClientSSLError(None, OSError("bad cert")))
    with pytest.raises(Node64TLSError):
        await api.get("/api/status")
    assert aioclient_mock.call_count == 1


async def _setup(hass: HomeAssistant, e: MockConfigEntry, **options) -> None:
    e.add_to_hass(hass)
    hass.config_entries.async_update_entry(e, options=options)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()


async def test_read_only_blocks_all_action_types(hass: HomeAssistant, fake_api: FakeNode64Api,
                                                  mock_config_entry: MockConfigEntry) -> None:
    await _setup(hass, mock_config_entry, **{CONF_READ_ONLY: True, CONF_ALLOW_WRITE: True})
    fake_api.calls.clear()
    reg = er.async_get(hass)
    entries = er.async_entries_for_config_entry(reg, mock_config_entry.entry_id)
    # Exercise all action families via HA services, including switches and select.
    actions = [("button", "press", e.entity_id, {}) for e in entries
               if e.domain == "button" and not e.unique_id.endswith("_refresh")]
    actions += [("switch", "turn_on", e.entity_id, {}) for e in entries if e.domain == "switch"]
    actions += [("select", "select_option", e.entity_id, {"option": "home"})
                for e in entries if e.domain == "select"]
    assert {a[0] for a in actions} == {"button", "switch", "select"}
    for domain, action, entity, extra in actions:
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(domain, action, {"entity_id": entity, **extra}, blocking=True)
    for service, data in (("dns64_pause", {"minutes": 5}), ("dns64_resume", {}),
                          ("api_call", {"method": "POST", "path": "/api/checks"}),
                          ("api_call", {"method": "GET", "path": "/api/push/token"})):
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(DOMAIN, service, data, blocking=True)
    assert not [call for call in fake_api.calls if call[0] != "GET" or call[1].startswith("/api/push/")]
    # Read-only polling and explicit refresh remain available.
    await mock_config_entry.runtime_data.async_refresh()
    assert mock_config_entry.runtime_data.last_update_success


async def test_minimal_diagnostics_and_extended_secret_filter(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    d = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    assert "rohdaten" not in d and "metriken_auszug" not in d
    assert "node64_testkey" not in json.dumps(d)
    sample = {"Authorization": "Bearer abc", "apiKey": "x", "PRIVATE_KEY": "y",
              "message": "token=abc node64_Secret123", "ok": 4}
    redacted = redact_detail(sample)
    assert redacted["ok"] == 4
    for secret in ("Bearer abc", "Secret123", "token=abc"):
        assert secret not in json.dumps(redacted)


async def test_admin_only_websockets(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry,
    hass_ws_client, hass_read_only_access_token: str,
) -> None:
    fake_api.responses["/api/honeypot/events?limit=400"] = []
    await _setup(hass, mock_config_entry, **{CONF_ADMIN_ONLY_CARDS: True})
    fake_api.calls.clear()
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    for i, command in enumerate(("node64/vpn", "node64/honeypot"), 1):
        await ws.send_json({"id": i, "type": command})
        result = await ws.receive_json()
        assert result["error"]["code"] == "unauthorized"
    assert not fake_api.calls
    admin = await hass_ws_client(hass)
    await admin.send_json({"id": 1, "type": "node64/vpn"})
    assert (await admin.receive_json())["success"]


def test_honeypot_minimized() -> None:
    assert _safe_event({"path": "/test?token=abc#frag", "credentials": "sensitive", "src": "192.0.2.1"}) == {
        "path": "/test", "src": "192.0.2.1"
    }
    assert _safe_status({"running": True, "api_key": "secret", "report": {"sources_today": 1, "secret": "secret"}}) == {
        "running": True, "report": {"sources_today": 1}
    }


async def test_invalid_host_and_tls_error_flow(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    from custom_components.node64.config_flow import validate_connection

    from .conftest import ENTRY_DATA

    fake_api.calls.clear()
    assert await validate_connection(hass, {**ENTRY_DATA, "host": "node@attacker.invalid"}) == ("invalid_host", None)
    assert not fake_api.calls
    fake_api.error = Node64TLSError("certificate")
    assert await validate_connection(hass, {**ENTRY_DATA, "ssl": True, "verify_ssl": True}) == ("tls_error", None)


async def test_verified_tls_defaults_for_new_entry(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    from homeassistant import config_entries
    from homeassistant.data_entry_flow import FlowResultType

    from .conftest import ENTRY_DATA

    first = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    form = await hass.config_entries.flow.async_configure(first["flow_id"], {"next_step_id": "manual"})
    assert form["type"] is FlowResultType.FORM
    defaults = {str(key): key.default() for key in form["data_schema"].schema if hasattr(key, "default")}
    assert defaults["verify_ssl"] is True
    payload = {k: v for k, v in ENTRY_DATA.items() if k != "verify_ssl"}
    result = await hass.config_entries.flow.async_configure(form["flow_id"], {**payload, "ssl": True})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].data["verify_ssl"] is True
    assert result["result"].options[CONF_ADMIN_ONLY_CARDS] is True


async def test_direct_client_rejects_traversal_before_request(hass: HomeAssistant, aioclient_mock) -> None:
    from custom_components.node64.api import Node64ResponseError

    api = Node64Api(async_get_clientsession(hass), "192.0.2.15", 8080, "test_key")
    for route in ("/api/%252e%252e/login", "/api/../login", "https://evil.invalid/api/status"):
        with pytest.raises(Node64ResponseError):
            await api.get(route)
    assert aioclient_mock.call_count == 0
