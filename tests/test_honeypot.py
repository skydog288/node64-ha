"""Tests für die Honeypot-Zusammenfassung (24 h) und ihren langsameren Abruf."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.node64.const import DOMAIN
from custom_components.node64.sensor import honeypot_attrs, honeypot_exploits

from .conftest import FakeNode64Api, load_api_fixture

STATS = load_api_fixture()["/api/honeypot/stats"]


def test_exploits_counts_all_exploit_kinds() -> None:
    assert honeypot_exploits(STATS) == 1729 + 3  # http:exploit + http:exploit:rce
    assert honeypot_exploits({"by_kind": []}) == 0
    assert honeypot_exploits(None) is None


def test_attrs_sorted_and_limited() -> None:
    attrs = honeypot_attrs(STATS)
    assert attrs["verschiedene_ips"] == 62
    assert attrs["exploit_versuche"] == 1732
    assert [c["land"] for c in attrs["top_laender"]] == ["DE", "BE", "ES", "GB", "US"]  # nach Anzahl, max. 5
    assert attrs["top_quellen"][0] == {"ip": "203.0.113.5", "land": "BE", "anzahl": 819}
    assert attrs["seit"] == "2026-12-04T19:05:50Z"
    assert "top_luecken" not in attrs  # Node vor 1.7.19 liefert kein by_cve


def test_attrs_top_cves() -> None:
    """Ab Node64 1.7.19: angegriffene Lücken (by_cve), häufigste zuerst, max. 5."""
    by_cve = [{"key": f"CVE-2026-{i}", "count": i} for i in range(1, 8)]
    attrs = honeypot_attrs({**STATS, "by_cve": by_cve})
    assert attrs["top_luecken"][0] == {"cve": "CVE-2026-7", "anzahl": 7}
    assert [c["cve"] for c in attrs["top_luecken"]] == [f"CVE-2026-{i}" for i in (7, 6, 5, 4, 3)]
    assert honeypot_attrs({**STATS, "by_cve": []})["top_luecken"] == []


def _state(hass: HomeAssistant, entry: MockConfigEntry, uid: str):
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{uid}")
    return hass.states.get(entity_id) if entity_id else None


async def test_sensors(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    events = _state(hass, mock_config_entry, "honeypot_events_24h")
    assert events.state == "2440"
    assert events.attributes["exploit_versuche"] == 1732
    assert events.attributes["friendly_name"] == "Node64 192.0.2.15 Honeypot64 Events (24 h)"
    assert _state(hass, mock_config_entry, "honeypot_exploits_24h").state == "1732"


async def test_fetched_every_five_minutes(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    def stats_calls() -> int:
        return sum(1 for _m, p, _j in fake_api.calls if p == "/api/honeypot/stats")

    assert stats_calls() == 1
    fake_api.responses["/api/honeypot/stats"]["events"] = 9999
    for _ in range(4):  # 4 Minuten: normale Abrufe, Honeypot nicht
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert stats_calls() == 1
    assert _state(hass, mock_config_entry, "honeypot_events_24h").state == "2440"  # letzter Stand bleibt

    freezer.tick(timedelta(seconds=61))  # jetzt > 5 Minuten
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert stats_calls() == 2
    assert _state(hass, mock_config_entry, "honeypot_events_24h").state == "9999"


async def test_no_sensor_without_honeypot(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    del fake_api.responses["/api/honeypot/stats"]  # Modul aus -> 404
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, mock_config_entry, "honeypot_events_24h") is None
