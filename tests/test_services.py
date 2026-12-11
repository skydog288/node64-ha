"""Tests für die abgesicherte Aktion node64.api_call und die Auswahl der Node."""

from __future__ import annotations

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser
import voluptuous as vol

from custom_components.node64.api import (
    Node64ApiError,
    Node64AuthError,
    Node64ConnectionError,
    Node64NotFound,
)
from custom_components.node64.const import CONF_ALLOW_WRITE, DOMAIN
from custom_components.node64.services import clean_path

from .conftest import ENTRY_DATA, FakeNode64Api


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _call(hass: HomeAssistant, data: dict, context: Context | None = None) -> dict:
    return await hass.services.async_call(
        DOMAIN, "api_call", data, blocking=True, return_response=True, context=context
    )


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/api/version", "/api/version"),
        ("/api/honeypot/events?limit=2000", "/api/honeypot/events?limit=2000"),
        ("/api//dns64/status/", "/api/dns64/status"),
        ("/api/./version", "/api/version"),
    ],
)
def test_clean_path_ok(path: str, expected: str) -> None:
    assert clean_path(path) == expected


@pytest.mark.parametrize(
    "path",
    [
        "/etc/passwd",
        "/api/../admin",
        "/api/x/../../etc",
        "http://evil.example/api/x",
        "//evil.example/api/x",
        "/api\\..\\x",
        "/apix/version",
        "api/version",
    ],
)
def test_clean_path_rejected(path: str) -> None:
    with pytest.raises(ServiceValidationError):
        clean_path(path)


async def test_get_allowed(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    await _setup(hass, mock_config_entry)
    result = await _call(hass, {"method": "GET", "path": "/api/version"})
    assert result["data"]["version"] == "1.7.16"


async def test_write_blocked_by_default(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    for method in ("POST", "PUT", "DELETE"):
        with pytest.raises(ServiceValidationError, match="is blocked"):
            await _call(hass, {"method": method, "path": "/api/modules/dns64/disable"})
    assert not [c for c in fake_api.calls if c[0] != "GET"]  # nichts wurde gesendet


async def test_write_allowed_with_option(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="NodeIdForTests000000000000000000", data=dict(ENTRY_DATA),
        options={CONF_ALLOW_WRITE: True}, minor_version=3,
    )
    await _setup(hass, entry)
    await _call(hass, {"method": "POST", "path": "/api/checks/x/run", "body": {"a": 1}})
    assert ("POST", "/api/checks/x/run", {"a": 1}) in fake_api.calls


async def test_admin_only(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, hass_admin_user: MockUser
) -> None:
    await _setup(hass, mock_config_entry)
    hass_admin_user.groups = []  # kein Admin mehr
    with pytest.raises(Unauthorized):
        await _call(hass, {"method": "GET", "path": "/api/version"}, Context(user_id=hass_admin_user.id))


async def test_automation_without_user_is_allowed(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    """Automationen laufen ohne Benutzer – deine Honeypot-Automation muss weiter funktionieren."""
    await _setup(hass, mock_config_entry)
    result = await _call(hass, {"method": "GET", "path": "/api/honeypot/stats"}, Context())
    assert result["data"]["events"] == 2440


async def test_target_by_config_entry(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    first = MockConfigEntry(domain=DOMAIN, unique_id="a", data=dict(ENTRY_DATA), minor_version=3, title="A")
    second = MockConfigEntry(
        domain=DOMAIN, unique_id="b", data={**ENTRY_DATA, "host": "192.0.2.16"}, minor_version=3, title="B"
    )
    await _setup(hass, first)
    await _setup(hass, second)

    with pytest.raises(ServiceValidationError, match="Several nodes"):
        await _call(hass, {"method": "GET", "path": "/api/version"})
    assert (await _call(hass, {"method": "GET", "path": "/api/version", "config_entry_id": second.entry_id}))["data"]
    # Das Feld "node" (bis 0.10) gibt es nicht mehr
    with pytest.raises(vol.Invalid):
        await _call(hass, {"method": "GET", "path": "/api/version", "node": "192.0.2.16"})
    with pytest.raises(ServiceValidationError):
        await _call(hass, {"method": "GET", "path": "/api/version", "config_entry_id": "gibtsnicht"})


async def test_no_node_loaded(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    await _setup(hass, mock_config_entry)
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    with pytest.raises(ServiceValidationError, match="No Node64"):
        await _call(hass, {"method": "GET", "path": "/api/version"})


@pytest.mark.parametrize(
    ("error", "key", "placeholders"),
    [
        pytest.param(Node64ConnectionError("Timeout"), "cannot_connect", None, id="connection"),
        pytest.param(Node64AuthError("nein"), "invalid_auth", None, id="auth"),
        pytest.param(Node64NotFound("/api/x"), "not_found", None, id="not_found"),
        pytest.param(Node64ApiError(500, "<html>interner Text</html>"), "http_error", {"status": "500"}, id="http"),
    ],
)
async def test_api_error_is_translated_without_raw_text(
    hass: HomeAssistant,
    fake_api: FakeNode64Api,
    mock_config_entry: MockConfigEntry,
    error: Exception,
    key: str,
    placeholders: dict[str, str] | None,
) -> None:
    await _setup(hass, mock_config_entry)
    fake_api.error = error
    with pytest.raises(HomeAssistantError) as exc:
        await hass.services.async_call(DOMAIN, "dns64_resume", {}, blocking=True)
    assert exc.value.translation_key == key
    assert exc.value.translation_placeholders == placeholders
    assert "interner Text" not in str(exc.value)
