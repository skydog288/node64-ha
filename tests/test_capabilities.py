"""OpenAPI modes, cache, firmware upgrades and integration behavior."""
from __future__ import annotations

from unittest.mock import patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.node64.api import Node64ResponseError
from custom_components.node64.capabilities import CACHE_TTL, OPENAPI_PATH, RETRY_INTERVAL, CapabilityManager, get_routes
from custom_components.node64.const import (
    CAPABILITY_AUTO,
    CAPABILITY_LEGACY,
    CAPABILITY_STRICT,
    CONF_CAPABILITY_MODE,
    DETAIL_ERROR,
)

from .conftest import FakeNode64Api


def spec(*paths: str) -> dict:
    return {"openapi": "3.1.0", "paths": {path: {"get": {}} for path in ("/api/status", *paths)}}


@pytest.mark.parametrize("payload", [None, [], {}, {"openapi": "3.1", "paths": {}},
    {"openapi": "3.1", "paths": {"/api/status": {"post": {}}}}])
def test_bad_specs(payload) -> None:
    with pytest.raises(Node64ResponseError):
        get_routes(payload)


def test_routes_only_get_and_relative_prefix() -> None:
    routes = get_routes({"openapi": "3.1.0", "servers": [{"url": "https://untrusted.invalid/api"}],
                         "paths": {"/status": {"get": {}}, "/monitor64/hosts/{host}": {"get": {}},
                                   "/write": {"post": {}}, "//untrusted.invalid": {"get": {}}}})
    assert routes == {"/api/status", "/api/monitor64/hosts/{host}"}


@pytest.mark.parametrize("mode,allowed", [(CAPABILITY_LEGACY, True), (CAPABILITY_AUTO, True),
                                           (CAPABILITY_STRICT, False)])
async def test_unavailable_modes(mode: str, allowed: bool) -> None:
    api = FakeNode64Api()
    manager = CapabilityManager(mode)
    with patch("custom_components.node64.capabilities.monotonic", return_value=100) as clock:
        await manager.refresh(api, "1")
        assert manager.supports("/api/checks") is allowed
        assert manager.supports("/api/status")
        await manager.refresh(api, "1")
        assert len(api.calls) == (0 if mode == CAPABILITY_LEGACY else 1)
        clock.return_value += RETRY_INTERVAL
        await manager.refresh(api, "1")
        assert len(api.calls) == (0 if mode == CAPABILITY_LEGACY else 2)


async def test_cache_version_and_refresh_failure() -> None:
    api = FakeNode64Api()
    api.responses[OPENAPI_PATH] = spec("/api/checks", "/api/monitor64/hosts/{host_id}")
    manager = CapabilityManager(CAPABILITY_STRICT)
    with patch("custom_components.node64.capabilities.monotonic", return_value=100) as clock:
        assert await manager.refresh(api, "1")
        assert manager.supports("/api/monitor64/hosts/{uid}")
        assert not manager.supports("/api/checks/extra")
        assert not await manager.refresh(api, "1")
        assert len(api.calls) == 1
        del api.responses[OPENAPI_PATH]
        clock.return_value += CACHE_TTL
        assert not await manager.refresh(api, "1")
        assert manager.state == "cached"
        assert manager.supports("/api/checks")
        assert await manager.refresh(api, "2")
        assert manager.state == "unverified"
        assert not manager.supports("/api/checks")
        api.responses[OPENAPI_PATH] = spec("/api/modules")
        clock.return_value += RETRY_INTERVAL
        assert await manager.refresh(api, "2")
        assert manager.supports("/api/modules")
        assert not manager.supports("/api/checks")


@pytest.mark.parametrize("mode", [CAPABILITY_AUTO, CAPABILITY_STRICT])
async def test_poll_supported_routes(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, mode: str
) -> None:
    fake_api.responses[OPENAPI_PATH] = spec("/api/checks", "/api/monitor64/hosts")
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_config_entry, options={CONF_CAPABILITY_MODE: mode})
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    c = mock_config_entry.runtime_data
    paths = [call[1] for call in fake_api.calls]
    assert set(paths) == {"/api/status", OPENAPI_PATH, "/api/checks", "/api/monitor64/hosts"}
    assert c.source_ok("checks")
    assert not c.source_ok("metrics")
    assert not c.source_ok(f"{DETAIL_ERROR}:host")
    assert c.missing == []
    fake_api.calls.clear()
    await c.async_refresh()
    assert OPENAPI_PATH not in [call[1] for call in fake_api.calls]
    fake_api.responses["/api/status"]["node"]["version"] = "2"
    fake_api.responses[OPENAPI_PATH] = spec("/api/modules")
    await c.async_refresh()
    assert c.source_ok("modules")
    assert not c.source_ok("checks")


async def test_legacy_and_auto_fallback(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert OPENAPI_PATH not in [call[1] for call in fake_api.calls]
    hass.config_entries.async_update_entry(mock_config_entry, options={CONF_CAPABILITY_MODE: CAPABILITY_AUTO})
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.runtime_data.capabilities.state == "fallback"
    assert mock_config_entry.runtime_data.source_ok("checks")


async def test_missing_capability_preserves_existing_guest_registry(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    from custom_components.node64.cleanup import guest_device_is_stale
    from custom_components.node64.const import DOMAIN

    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    reg = er.async_get(hass)
    guests = {e.entity_id for e in er.async_entries_for_config_entry(reg, mock_config_entry.entry_id)
              if "_guest_" in e.unique_id}
    assert guests
    fake_api.responses[OPENAPI_PATH] = spec("/api/monitor64/hosts")
    hass.config_entries.async_update_entry(mock_config_entry, options={CONF_CAPABILITY_MODE: CAPABILITY_STRICT})
    assert await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    c = mock_config_entry.runtime_data
    for _ in range(4):
        await c.async_refresh()
    assert all(reg.async_get(entity_id) is not None for entity_id in guests)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), mock_config_entry.entry_id)
    guest = next(d for d in devices if any(domain == DOMAIN and "_guest_" in ident
                                           for domain, ident in d.identifiers))
    assert not guest_device_is_stale(c, mock_config_entry, guest)


async def test_strict_missing_spec_keeps_status_only(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_config_entry, options={CONF_CAPABILITY_MODE: CAPABILITY_STRICT})
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    c = mock_config_entry.runtime_data
    assert c.last_update_success
    assert c.capabilities.state == "unverified"
    assert c.source_ok("status")
    assert not c.source_ok("checks")
    assert {call[1] for call in fake_api.calls} == {"/api/status", OPENAPI_PATH}
