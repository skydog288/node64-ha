"""Tests für Kachelwerte und Datenträger aus den Host-Details (Node64 ab 1.7.16)."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.node64.cleanup import MISSES_BEFORE_REMOVAL, parse_dynamic
from custom_components.node64.const import DOMAIN
from custom_components.node64.tiles import disk_from_detail, has_tiles, tile_metric

from .conftest import FakeNode64Api

HOST = "uid-gw-snmp"
DETAIL = f"/api/monitor64/hosts/{HOST}"


def _metric(name: str, value: float, unit: str = "", **extra: object) -> dict:
    return {"name": name, "value": value, "unit": unit, "status": {"state": "ok"}, **extra}


def _detail(*services: dict) -> dict:
    return {"host": {"uid": HOST, "name": "Gateway", "kind": "snmp"}, "state": "ok", "services": list(services)}


TONER = {
    "key": "printer:toner_k", "name": "Toner schwarz", "kind": "printer", "state": "ok", "category": "system",
    "tile": True, "metrics": [_metric("pages", 1234), _metric("level", 42.5, "%", rule="printer.level")],
}
DISK_ROOT = {
    "key": "fs:/", "name": "/", "kind": "fs", "state": "ok", "category": "storage",
    "metrics": [_metric("used", 71.2, "%", rule="fs.used"), _metric("trend_days", 1e6, "d")],
}
DISK_DATA = {
    "key": "fs:/data", "name": "/data", "kind": "fs", "state": "ok", "category": "storage",
    "metrics": [_metric("used", 35.0, "%")],
}


# --- Hilfsfunktionen -------------------------------------------------------------------------


def test_has_tiles() -> None:
    assert has_tiles({"meters": [{"label": "svc", "value": 1}]})
    assert not has_tiles({"meters": [{"label": "cpu", "value": 1}, {"label": "disk", "value": 2}]})
    assert not has_tiles({})


def test_disk_from_detail_like_node() -> None:
    stale = {**DISK_DATA, "key": "fs:/old", "metrics": [_metric("used", 99.0, "%", stale_at="2026-12-07T10:00:00Z")]}
    bytes_only = {**DISK_DATA, "key": "fs:/b", "metrics": [_metric("used", 5e9, "B")]}
    pbs = {"key": "ds:backup", "name": "backup", "kind": "ds", "metrics": [_metric("used", 52.0, "%")]}
    mem = {"key": "mem", "kind": "mem", "metrics": [_metric("used", 97.0, "%")]}
    assert disk_from_detail(_detail(DISK_ROOT, DISK_DATA, stale, bytes_only, pbs, mem)) == 71.2
    assert disk_from_detail(_detail(pbs)) == 52.0
    assert disk_from_detail(_detail(mem)) is None


@pytest.mark.parametrize(
    ("metrics", "expected"),
    [
        ([_metric("pages", 1), _metric("level", 40, "%", rule="x")], "level"),  # % mit Schwelle
        ([_metric("temp", 40, "°C", rule="x"), _metric("level", 40, "%")], "level"),  # % vor Schwelle
        ([_metric("pages", 1), _metric("temp", 40, "°C", rule="x")], "temp"),  # Schwelle vor erstem
        ([_metric("pages", 1), _metric("other", 2)], "pages"),  # sonst der erste
        ([_metric("trend_days", 3, "d", rule="x"), _metric("pages", 1)], "pages"),  # Prognose nie
        ([_metric("level", 40, "%", stale_at="2026-12-07T10:00:00Z")], None),  # veraltet nie
    ],
)
def test_tile_metric_like_node(metrics: list[dict], expected: str | None) -> None:
    m = tile_metric({"metrics": metrics})
    assert (m["name"] if m else None) == expected


def test_tile_uid_is_dynamic() -> None:
    fam, obj = parse_dynamic("tile_uid-gw-snmp/printer:toner_k")
    assert (fam.prefix, obj) == ("tile_", "uid-gw-snmp/printer:toner_k")


# --- In Home Assistant -----------------------------------------------------------------------


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, times: int = 1) -> None:
    for _ in range(times):
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


def _entity_id(hass: HomeAssistant, entry: MockConfigEntry, uid: str) -> str | None:
    return er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{uid}")


def _with_tiles(api: FakeNode64Api, *services: dict) -> None:
    """Der SNMP-Host hat Kachelwerte gewählt: in der Host-Liste nur noch "svc"-Balken, kein "disk"."""
    host = next(h for h in api.responses["/api/monitor64/hosts"] if h["uid"] == HOST)
    host["meters"] = [
        {"label": "svc", "value": 42.5, "state": "ok", "name": "Toner schwarz", "unit": "%", "key": "level"}
    ]
    api.responses[DETAIL] = _detail(*services)


async def test_disk_from_detail_when_host_has_tiles(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    _with_tiles(fake_api, TONER, DISK_ROOT, DISK_DATA)
    await _setup(hass, mock_config_entry)

    disk = _entity_id(hass, mock_config_entry, f"host_{HOST}_disk")
    assert disk is not None
    assert float(hass.states.get(disk).state) == 71.2
    assert ("GET", DETAIL, None) in fake_api.calls


async def test_disk_from_meters_unchanged(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Ohne Kachelwerte: Balken der Host-Liste wie bisher, keine zusätzliche Abfrage (außer im Prüflauf)."""
    await _setup(hass, mock_config_entry)
    assert float(hass.states.get(_entity_id(hass, mock_config_entry, "host_uid-srv_disk")).state) == 18.86
    fake_api.calls.clear()
    await _tick(hass, freezer)
    assert ("GET", DETAIL, None) not in fake_api.calls


async def test_tile_host_polled_every_cycle(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    _with_tiles(fake_api, TONER, DISK_ROOT)
    await _setup(hass, mock_config_entry)
    fake_api.calls.clear()
    await _tick(hass, freezer)
    assert ("GET", DETAIL, None) in fake_api.calls


async def test_tile_sensor(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    _with_tiles(fake_api, TONER, DISK_ROOT)
    await _setup(hass, mock_config_entry)

    state = hass.states.get(_entity_id(hass, mock_config_entry, f"tile_{HOST}/printer:toner_k"))
    assert float(state.state) == 42.5
    assert state.attributes["unit_of_measurement"] == "%"
    assert state.attributes["friendly_name"].endswith("Toner schwarz")
    # Nur Dienste mit tile: true
    assert _entity_id(hass, mock_config_entry, f"tile_{HOST}/fs:/") is None


async def test_tile_updates_and_keeps_its_metric(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    _with_tiles(fake_api, TONER, DISK_ROOT)
    await _setup(hass, mock_config_entry)
    tile = _entity_id(hass, mock_config_entry, f"tile_{HOST}/printer:toner_k")

    fake_api.responses[DETAIL]["services"][0]["metrics"][1]["value"] = 30.0
    await _tick(hass, freezer)
    assert float(hass.states.get(tile).state) == 30.0

    # Wählt die Node gerade einen anderen Messwert (z. B. "level" veraltet), bleibt der Sensor bei seinem:
    # unbekannt statt plötzlich Seitenzahlen in %
    fake_api.responses[DETAIL]["services"][0]["metrics"][1]["stale_at"] = "2026-12-07T10:00:00Z"
    await _tick(hass, freezer)
    assert hass.states.get(tile).attributes["unit_of_measurement"] == "%"


async def test_tile_removed_after_grace_period(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    _with_tiles(fake_api, TONER, DISK_ROOT)
    await _setup(hass, mock_config_entry)
    uid = f"tile_{HOST}/printer:toner_k"
    assert _entity_id(hass, mock_config_entry, uid) is not None

    fake_api.responses[DETAIL] = _detail({**TONER, "tile": False}, DISK_ROOT)
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL - 1)
    assert _entity_id(hass, mock_config_entry, uid) is not None
    await _tick(hass, freezer)
    assert _entity_id(hass, mock_config_entry, uid) is None
