"""Tests für den HTTP-Client (Statuscodes, JSON/Text, Fehler)."""

from __future__ import annotations

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.node64.api import (
    Node64Api,
    Node64ApiError,
    Node64AuthError,
    Node64ConnectionError,
    Node64NotFound,
    Node64ResponseError,
)

BASE = "http://192.0.2.15:8080"


def _api(hass: HomeAssistant, ssl: bool = False) -> Node64Api:
    return Node64Api(async_get_clientsession(hass), "192.0.2.15", 8080, "node64_key", ssl)


async def test_json_and_headers(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{BASE}/api/status", json={"ok": True})
    assert await _api(hass).get("/api/status") == {"ok": True}
    _method, _url, _data, headers = aioclient_mock.mock_calls[0]
    assert headers["Authorization"] == "Bearer node64_key"
    assert headers["X-Agent-Actor"] == "homeassistant"


async def test_https_base_url(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get("https://192.0.2.15:8080/api/version", json={"version": "1"})
    assert await _api(hass, ssl=True).get("/api/version") == {"version": "1"}


async def test_text_empty_and_non_json(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{BASE}/api/metrics", text="node64_up 1\n")
    aioclient_mock.get(f"{BASE}/api/empty", text="   ")
    aioclient_mock.get(f"{BASE}/api/plain", text="kein json")
    aioclient_mock.post(f"{BASE}/api/nocontent", status=204)
    api = _api(hass)
    assert await api.get_text("/api/metrics") == "node64_up 1\n"
    assert await api.get("/api/empty") is None
    with pytest.raises(Node64ResponseError):
        await api.get("/api/plain")
    assert await api.post("/api/nocontent", {"a": 1}) is None


@pytest.mark.parametrize(
    ("status", "error"),
    [(302, Node64ApiError), (401, Node64AuthError), (404, Node64NotFound),
     (500, Node64ApiError), (429, Node64ApiError)],
)
async def test_http_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int, error: type[Exception]
) -> None:
    aioclient_mock.get(f"{BASE}/api/x", status=status, text="nope")
    with pytest.raises(error):
        await _api(hass).get("/api/x")


@pytest.mark.parametrize("exc", [aiohttp.ClientError("weg"), TimeoutError()])
async def test_connection_errors(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, exc: Exception) -> None:
    aioclient_mock.get(f"{BASE}/api/x", exc=exc)
    with pytest.raises(Node64ConnectionError):
        await _api(hass).get("/api/x")


async def test_html_not_returned_as_json(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{BASE}/api/status", text="<html>Login</html>")
    with pytest.raises(Node64ResponseError):
        await _api(hass).get("/api/status")


async def test_html_not_returned_as_metrics(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{BASE}/api/metrics", text="<html>Login</html>")
    with pytest.raises(Node64ResponseError):
        await _api(hass).get_text("/api/metrics")
