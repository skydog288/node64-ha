"""Tests für die VPN-Karte: WebSocket-Befehl node64/vpn, neue Attribute und die mitgelieferte Datei."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.node64.const import DOMAIN
from custom_components.node64.wargames import FRONTEND_DIR, VPN_CARD_FILE

from .conftest import FakeNode64Api


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _vpn(hass: HomeAssistant, hass_ws_client, token: str | None = None) -> dict:
    ws = await hass_ws_client(hass, token) if token else await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "node64/vpn"})
    msg = await ws.receive_json()
    assert msg["success"], msg
    return msg["result"]


async def test_topology(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, hass_ws_client
) -> None:
    await _setup(hass, mock_config_entry)
    res = await _vpn(hass, hass_ws_client)
    assert res["supported"] is True
    assert isinstance(res["updated"], float)
    assert res["home_nets"] == ["192.0.2.0/24"]
    assert res["node"]["host"]
    (srv,) = res["servers"]
    assert srv["name"] == "Familie" and srv["net4"] == "198.51.100.0/24" and srv["port"] == 51821
    assert srv["running"] is True and srv["connected"] == 1
    assert set(srv["entities"]) == {"running", "connected", "switch"}
    assert srv["device_id"]
    handy, gast = srv["devices"]
    assert handy["name"] == "Handy" and handy["connected"] is True and handy["access"] == "home"
    assert handy["networks"] == ["203.0.113.0/24"]
    assert handy["rx_bytes"] == 121104 and handy["tx_bytes"] == 248960
    assert {"connected", "rx", "tx", "switch", "access"} <= set(handy["entities"])
    assert hass.states.get(handy["entities"]["connected"]).state == "on"
    assert gast["connected"] is False and gast["networks"] == []
    (cli,) = res["clients"]
    assert cli["name"] == "Büro" and cli["networks"] == [{"network": "10.20.0.0/16", "state": "on"}]
    assert res["uplink"]["connected"] is False and res["uplink"]["entity"]


async def test_topology_keeps_secrets_out(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, hass_ws_client
) -> None:
    await _setup(hass, mock_config_entry)
    raw = json.dumps(await _vpn(hass, hass_ws_client))
    for secret in ("PUBKEY", "PEERKEY", "OWNKEY", "203.0.113.7", "office.example.org", "gw.example.net"):
        assert secret not in raw, secret


async def test_topology_for_non_admin(
    hass: HomeAssistant,
    fake_api: FakeNode64Api,
    mock_config_entry: MockConfigEntry,
    hass_ws_client,
    hass_read_only_access_token: str,
) -> None:
    """Auch auf Wandtablets mit normalem Benutzer."""
    await _setup(hass, mock_config_entry)
    res = await _vpn(hass, hass_ws_client, hass_read_only_access_token)
    assert len(res["servers"]) == 1


async def test_topology_without_routing(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, hass_ws_client
) -> None:
    """Ältere Node ohne /api/vpn64/routing: Heimnetz aus dem Status, keine Netze hinter Geräten."""
    fake_api.responses.pop("/api/vpn64/routing")
    await _setup(hass, mock_config_entry)
    res = await _vpn(hass, hass_ws_client)
    assert res["home_nets"] == ["192.0.2.0/24"]
    assert res["servers"][0]["devices"][0]["networks"] == []


async def test_topology_module_off(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, hass_ws_client
) -> None:
    for path in ("/api/vpn64/status", "/api/vpn64/clients", "/api/vpn64/uplink", "/api/vpn64/routing"):
        fake_api.responses.pop(path)
    await _setup(hass, mock_config_entry)
    res = await _vpn(hass, hass_ws_client)
    assert res["supported"] is False and res["servers"] == [] and res["clients"] == []


async def test_new_attributes(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, hass_ws_client
) -> None:
    await _setup(hass, mock_config_entry)
    res = await _vpn(hass, hass_ws_client)
    srv = res["servers"][0]
    handy = srv["devices"][0]
    assert hass.states.get(srv["entities"]["running"]).attributes["net4"] == "198.51.100.0/24"
    assert hass.states.get(handy["entities"]["connected"]).attributes["networks"] == ["203.0.113.0/24"]
    ready_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{mock_config_entry.entry_id}_vpn64_ready"
    )
    ready = hass.states.get(ready_id)
    assert ready.attributes["home_nets"] == ["192.0.2.0/24"]


def test_vpn_card_bundled() -> None:
    """VPN-Karte: liegt bei, lädt nichts aus dem Internet, keine privaten Daten."""
    js = (FRONTEND_DIR / VPN_CARD_FILE).read_text(encoding="utf-8")
    assert "https://" not in js.replace("https://github.com/skydog288/node64-ha", "")
    assert "const TAG = 'node64-vpn-card'" in js and "customElements.define(TAG" in js
    assert "node64/vpn" in js and "static getConfigForm()" in js
    assert "api_call" not in js
    for private in ("itbutsmart", "192.168.", "bavernsee", "achternkaten", "dennis"):
        assert private not in js.lower(), private


async def test_vpn_stale_after_partial_error_and_recovers(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer
) -> None:
    from datetime import timedelta
    from unittest.mock import patch

    from custom_components.node64.api import Node64ConnectionError
    from custom_components.node64.vpnmap import topology

    await _setup(hass, mock_config_entry)
    c = mock_config_entry.runtime_data
    before = topology(hass, c)
    assert before["freshness"] == "fresh"
    request = fake_api.request

    async def failing(method, path, **kwargs):
        if path == "/api/vpn64/clients":
            raise Node64ConnectionError("offline")
        return await request(method, path, **kwargs)

    freezer.tick(timedelta(seconds=30))
    with patch.object(fake_api, "request", side_effect=failing):
        await c.async_refresh()
    stale = topology(hass, c)
    assert c.last_update_success
    assert stale["freshness"] == "stale"
    assert stale["updated"] == before["updated"]
    assert stale["source_updated"]["vpn64_status"] > before["updated"]
    assert stale["stale_sources"] == ["vpn64_clients"]
    assert stale["clients"] == before["clients"]
    freezer.tick(timedelta(seconds=30))
    await c.async_refresh()
    fresh = topology(hass, c)
    assert fresh["freshness"] == "fresh"
    assert fresh["updated"] > stale["updated"]


async def test_vpn_core_failure_and_age(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer
) -> None:
    from datetime import timedelta

    from custom_components.node64.api import Node64ConnectionError
    from custom_components.node64.vpnmap import topology

    await _setup(hass, mock_config_entry)
    c = mock_config_entry.runtime_data
    initial = topology(hass, c)
    freezer.tick(timedelta(seconds=initial["max_age_seconds"] + 1))
    assert topology(hass, c)["freshness"] == "stale"
    fake_api.error = Node64ConnectionError("offline")
    await c.async_refresh()
    current = topology(hass, c)
    assert current["freshness"] == "stale" and current["updated"] == initial["updated"]
    assert current["servers"] == initial["servers"]
    fake_api.error = None
    await c.async_refresh()
    assert topology(hass, c)["freshness"] == "fresh"
