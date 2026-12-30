"""Tests for request cooldown, Retry-After, and adaptive polling."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.node64.api import Node64Api, Node64ConnectionError, Node64RateLimitError
from custom_components.node64.rate_limit import DEFAULT_RETRY_AFTER, RequestLimiter, retry_after_seconds

from .conftest import FakeNode64Api


@pytest.mark.parametrize(("value", "expected"), [("120", 120), ("0", 1), (None, DEFAULT_RETRY_AFTER),
    ("invalid", DEFAULT_RETRY_AFTER), ("nan", DEFAULT_RETRY_AFTER), ("-1", DEFAULT_RETRY_AFTER)])
def test_retry_after(value, expected) -> None:
    assert retry_after_seconds(value) == expected


def test_http_date() -> None:
    future = datetime.now(UTC) + timedelta(seconds=120)
    assert 118 <= retry_after_seconds(format_datetime(future, usegmt=True)) <= 120


async def test_shared_cooldown_and_no_write_retry(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    api = Node64Api(async_get_clientsession(hass), "192.0.2.15", 8080, "test_key")
    aioclient_mock.get(f"{api.base_url}/api/status", status=429, headers={"Retry-After": "120"})
    aioclient_mock.post(f"{api.base_url}/api/action", status=204)
    with patch("custom_components.node64.rate_limit.monotonic", return_value=100) as clock:
        with pytest.raises(Node64RateLimitError, match="429") as err:
            await api.get("/api/status")
        assert err.value.retry_after == 120
        with pytest.raises(Node64RateLimitError):
            await api.post("/api/action")
        assert aioclient_mock.call_count == 1
        clock.return_value = 221
        await api.post("/api/action")
        assert aioclient_mock.call_count == 2


async def test_limiter_backoff_resets() -> None:
    limiter = RequestLimiter()
    with patch("custom_components.node64.rate_limit.monotonic", return_value=100) as clock:
        assert limiter.defer(1) == 30
        assert await limiter.acquire_start() == 30
        clock.return_value = 131
        assert limiter.defer(1) == 60
        clock.return_value = 192
        limiter.success()
        assert limiter.defer(1) == 30


async def test_adaptive_polling_legacy(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    c = mock_config_entry.runtime_data
    fake_api.calls.clear()
    fake_api.error = Node64RateLimitError(180)
    await c.async_refresh()
    assert c.update_interval.total_seconds() == 180
    assert [call[1] for call in fake_api.calls] == ["/api/status"]
    assert not c.last_update_success
    fake_api.error = Node64ConnectionError("offline")
    await c.async_refresh()
    assert c.update_interval.total_seconds() == 240
    fake_api.error = None
    await c.async_refresh()
    assert c.last_update_success
    assert c.update_interval.total_seconds() == 120
    await c.async_refresh()
    assert c.update_interval.total_seconds() == 60


async def test_optional_rate_limit_keeps_data_but_backs_off(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    c = mock_config_entry.runtime_data
    old_checks = c.data["checks"]
    request = fake_api.request

    async def limited(method, path, **kwargs):
        if path == "/api/checks":
            raise Node64RateLimitError(210)
        return await request(method, path, **kwargs)

    with patch.object(fake_api, "request", side_effect=limited):
        await c.async_refresh()
    assert c.last_update_success
    assert c.data["checks"] == old_checks
    assert c.update_interval.total_seconds() == 210
    assert "checks" not in c.missing
    await c.async_refresh()
    assert c.update_interval.total_seconds() == 60
