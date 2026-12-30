"""Regressionstests für P1 (Antworten) und P2 (Healthcheck-Geheimnisse)."""
from __future__ import annotations

import json

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.node64.api import Node64ApiError, Node64ConnectionError, Node64NotFound, Node64ResponseError
from custom_components.node64.config_flow import validate_connection
from custom_components.node64.const import DOMAIN, FAILURES_BEFORE_STALE
from custom_components.node64.diagnostics import async_get_config_entry_diagnostics
from custom_components.node64.helpers import hash_check_id
from custom_components.node64.migration import async_migrate_check_ids
from custom_components.node64.validation import validate_response

from .conftest import ENTRY_DATA, FakeNode64Api


@pytest.mark.parametrize("value", [None, "", [], {}, {"ok": True}, {"node": []}, "<html>Login</html>"])
async def test_invalid_status_rejected_in_config_flow(hass: HomeAssistant, fake_api: FakeNode64Api, value) -> None:
    fake_api.responses["/api/status"] = value
    error, uid = await validate_connection(hass, ENTRY_DATA)
    assert error is not None
    assert uid is None


@pytest.mark.parametrize(
    "value", [None, "[]", {}, {"error": {}}, {"checks": "wrong"}, [{"error": "failed"}], [None], [1]]
)
def test_invalid_collection_rejected(value) -> None:
    with pytest.raises(Node64ResponseError):
        validate_response("checks", value)


@pytest.mark.parametrize("value", [[], {"checks": []}, {"id": {"name": "check"}}])
def test_valid_collection_accepted(value) -> None:
    assert validate_response("checks", value) == value


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize("error", [Node64ApiError(500, "x"), Node64NotFound("x"), Node64ConnectionError("timeout")])
async def test_status_is_mandatory(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, monkeypatch, error
) -> None:
    await _setup(hass, mock_config_entry)
    c = mock_config_entry.runtime_data
    original = fake_api.request

    async def broken(method, path, json=None, text=False):
        if path == "/api/status":
            raise error
        return await original(method, path, json, text)

    with monkeypatch.context() as m:
        m.setattr(fake_api, "request", broken)
        await c.async_refresh()
        assert c.last_update_success is False
        assert "status" not in c.missing
    await c.async_refresh()
    assert c.last_update_success is True


async def test_status_invalid_on_initial_setup(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    fake_api.responses["/api/status"] = {"ok": True}
    mock_config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_malformed_checks_do_not_clear_alarm(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    c = mock_config_entry.runtime_data
    reg = er.async_get(hass)
    entity = reg.async_get_entity_id("binary_sensor", DOMAIN, f"{mock_config_entry.entry_id}_any_check_down")
    assert hass.states.get(entity).state == STATE_ON
    valid = fake_api.responses["/api/checks"]
    fake_api.responses["/api/checks"] = {"checks": "invalid"}
    await c.async_refresh()
    assert hass.states.get(entity).state == STATE_ON
    for _ in range(FAILURES_BEFORE_STALE - 1):
        await c.async_refresh()
    assert hass.states.get(entity).state == STATE_UNAVAILABLE
    assert "checks" in c.errors
    fake_api.responses["/api/checks"] = valid
    await c.async_refresh()
    assert hass.states.get(entity).state == STATE_ON


async def test_migration_and_push_button(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    e = mock_config_entry
    e.add_to_hass(hass)
    reg = er.async_get(hass)
    token = "tok-nas"
    prefix = f"{e.entry_id}_check_"
    old = reg.async_get_or_create("binary_sensor", DOMAIN, prefix + token, config_entry=e,
                                  suggested_object_id="keep_nas").entity_id
    push = reg.async_get_or_create("button", DOMAIN, prefix + token + "_run", config_entry=e,
                                   suggested_object_id="old_push").entity_id
    fake_api.responses["/api/checks"][1]["type"] = "push"
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    assert reg.async_get(old).unique_id == prefix + hash_check_id(token)
    assert reg.async_get(push) is None
    assert reg.async_get_entity_id("button", DOMAIN, prefix + hash_check_id(token) + "_run") is None
    assert all(token not in x.unique_id for x in er.async_entries_for_config_entry(reg, e.entry_id))
    # Zweiter Durchlauf verändert keine bereits gehashte ID.
    async_migrate_check_ids(hass, e)
    assert reg.async_get(old).unique_id == prefix + hash_check_id(token)


async def test_check_token_not_in_diagnostics_or_attributes(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    token = "secret-test-token-with-slash/abc"
    check = fake_api.responses["/api/checks"][0]
    check["token"] = token
    check["name"] = token
    check["target"] = f"https://example.net/{token}"
    check["state"]["last_message"] = f"Ping {token}"
    await _setup(hass, mock_config_entry)
    hass.config_entries.async_update_entry(mock_config_entry, options={"diagnostic_details": True})
    reg = er.async_get(hass)
    e = mock_config_entry
    entity = reg.async_get_entity_id("binary_sensor", DOMAIN, f"{e.entry_id}_check_{hash_check_id(token)}")
    assert entity is not None
    assert token not in json.dumps(dict(hass.states.get(entity).attributes))
    assert token not in json.dumps(await async_get_config_entry_diagnostics(hass, e))
    assert all(token not in x.unique_id for x in er.async_entries_for_config_entry(reg, e.entry_id))


@pytest.mark.parametrize(("source", "payload"), [
    ("monitor_overview", {"counts": "wrong"}),
    ("dns64_status", {"blocking": []}),
    ("vpn64_status", {"ready": "yes", "servers": []}),
    ("monitor_guests", {"services": [None]}),
    ("metrics", "<html>Login</html>"),
])
def test_wrong_endpoint_field_type(source, payload) -> None:
    with pytest.raises(Node64ResponseError):
        validate_response(source, payload)
