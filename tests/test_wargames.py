"""Tests für die WARgames-Karte: WebSocket-Befehl node64/honeypot und Auslieferung der Dateien."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.node64.const import DOMAIN
from custom_components.node64.wargames import (
    CARD_FILE,
    FRONTEND_DIR,
    HOST_CARD_FILE,
    URL_BASE,
    VPN_CARD_FILE,
    async_setup_frontend,
)

from .conftest import ENTRY_DATA, FakeNode64Api

EVENTS = [
    {"time": "2026-12-11T08:00:00Z", "src": "203.0.113.7", "country": "CN", "kind": "http:exploit", "path": "/.env"},
    {"time": "2026-12-11T08:01:00Z", "src": "198.51.100.9", "country": "US", "kind": "scan", "path": "/"},
]
STATUS = {"running": True, "report": {"sources_today": 12, "sources_total": 3400}}


def _add_honeypot(api: FakeNode64Api, limit: int = 400) -> None:
    api.responses[f"/api/honeypot/events?limit={limit}"] = EVENTS
    api.responses["/api/honeypot/status"] = STATUS


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_honeypot_events_and_status(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, hass_ws_client
) -> None:
    _add_honeypot(fake_api)
    await _setup(hass, mock_config_entry)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "node64/honeypot"})
    msg = await ws.receive_json()
    assert msg["success"]
    assert msg["result"] == {"events": EVENTS, "status": STATUS}


async def test_honeypot_for_non_admin(
    hass: HomeAssistant,
    fake_api: FakeNode64Api,
    mock_config_entry: MockConfigEntry,
    hass_ws_client,
    hass_read_only_access_token: str,
) -> None:
    """Die Karte soll auch auf Wandtablets mit normalem Benutzer laufen (api_call ist nur für Admins)."""
    _add_honeypot(fake_api, limit=150)
    await _setup(hass, mock_config_entry)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": "node64/honeypot", "limit": 150})
    msg = await ws.receive_json()
    assert msg["success"]
    assert len(msg["result"]["events"]) == 2


async def test_honeypot_status_optional(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, hass_ws_client
) -> None:
    fake_api.responses["/api/honeypot/events?limit=400"] = {"events": EVENTS}  # auch als Objekt
    await _setup(hass, mock_config_entry)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "node64/honeypot"})
    msg = await ws.receive_json()
    assert msg["success"]
    assert msg["result"] == {"events": EVENTS, "status": None}


async def test_honeypot_module_off(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, hass_ws_client
) -> None:
    await _setup(hass, mock_config_entry)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "node64/honeypot"})
    msg = await ws.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "not_found"


async def test_honeypot_limit_checked(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, hass_ws_client
) -> None:
    await _setup(hass, mock_config_entry)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "node64/honeypot", "limit": 5000})
    msg = await ws.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "invalid_format"


async def test_honeypot_picks_node(hass: HomeAssistant, fake_api: FakeNode64Api, hass_ws_client) -> None:
    first = MockConfigEntry(domain=DOMAIN, unique_id="a", data=dict(ENTRY_DATA), minor_version=3, title="A")
    second = MockConfigEntry(
        domain=DOMAIN, unique_id="b", data={**ENTRY_DATA, "host": "192.0.2.16"}, minor_version=3, title="B"
    )
    _add_honeypot(fake_api)
    await _setup(hass, first)
    await _setup(hass, second)
    ws = await hass_ws_client(hass)

    await ws.send_json({"id": 1, "type": "node64/honeypot"})
    msg = await ws.receive_json()
    assert msg["error"]["code"] == "node_not_found"  # zwei Nodes, keine gewählt

    await ws.send_json({"id": 2, "type": "node64/honeypot", "config_entry_id": second.entry_id})
    assert (await ws.receive_json())["success"]


async def test_frontend_files_registered(hass: HomeAssistant) -> None:
    from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL

    hass.http = MagicMock()
    hass.http.async_register_static_paths = AsyncMock()
    urls = MagicMock()
    hass.data[DATA_EXTRA_MODULE_URL] = urls
    await async_setup_frontend(hass)

    (config,) = hass.http.async_register_static_paths.call_args.args[0]
    assert config.url_path == URL_BASE
    assert config.path == str(FRONTEND_DIR)
    added = [c.args[0] for c in urls.add.call_args_list]
    assert [u.split("?")[0] for u in added] == [
        f"{URL_BASE}/{CARD_FILE}", f"{URL_BASE}/{HOST_CARD_FILE}", f"{URL_BASE}/{VPN_CARD_FILE}"
    ]
    assert all("?v=" in u for u in added)


async def test_frontend_without_http(hass: HomeAssistant) -> None:
    hass.http = None
    await async_setup_frontend(hass)  # kein Fehler


def test_bundled_files() -> None:
    """Karte, Schrift, Weltkarte und Lizenzen liegen bei; die Karte lädt nichts aus dem Internet."""
    for name in (CARD_FILE, "vt323.woff2", "land-110m.json", "LICENSE-VT323.txt", "LICENSE-world-atlas.txt"):
        assert (FRONTEND_DIR / name).is_file(), name
    js = (FRONTEND_DIR / CARD_FILE).read_text(encoding="utf-8")
    assert "https://" not in js.replace("https://github.com/skydog288/node64-ha", "")
    assert "customElements.define('node64-wargames'" in js
    assert "node64.api_call" not in js and "'api_call'" not in js
    assert "itbutsmart" not in js.lower()


def test_host_card_bundled() -> None:
    """Host-Karte: liegt bei, lädt nichts aus dem Internet, hat einen visuellen Editor."""
    js = (FRONTEND_DIR / HOST_CARD_FILE).read_text(encoding="utf-8")
    assert "https://" not in js.replace("https://github.com/skydog288/node64-ha", "")
    assert "customElements.define(TAG" in js and "const TAG = 'node64-host-card'" in js
    assert "static getConfigForm()" in js and "static getStubConfig(" in js
    assert "history/history_during_period" in js
    assert "api_call" not in js
    assert "itbutsmart" not in js.lower() and "192.168." not in js
