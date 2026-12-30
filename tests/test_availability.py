"""Ausfall einzelner Endpunkte: nie falsche Entwarnung, nie beliebig alte Werte."""

from __future__ import annotations

from typing import Any

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.node64.api import Node64ApiError, Node64NotFound
from custom_components.node64.cleanup import FIXED_UIDS
from custom_components.node64.const import DETAIL_ERROR, FAILURES_BEFORE_STALE
from custom_components.node64.helpers import hash_check_id
from custom_components.node64.sources import FIXED_SOURCES, sources_for

from .conftest import FakeNode64Api

METRIC = "metric:node64_ipam64_unknown_devices|"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry, times: int = 1) -> None:
    for _ in range(times):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()


def _state(hass: HomeAssistant, entry: MockConfigEntry, platform: str, uid: str) -> str:
    eid = er.async_get(hass).async_get_entity_id(platform, "node64", f"{entry.entry_id}_{uid}")
    assert eid, uid
    return hass.states.get(eid).state


def _fail(monkeypatch: pytest.MonkeyPatch, api: FakeNode64Api, match: Any, err: Exception) -> None:
    """GET-Anfragen, deren Pfad auf ``match`` passt, mit ``err`` scheitern lassen."""
    original = FakeNode64Api.request

    async def request(method: str, path: str, json: Any = None, text: bool = False) -> Any:
        if method == "GET" and match(path):
            raise err
        return await original(api, method, path, json, text)

    monkeypatch.setattr(api, "request", request)


async def test_module_off_is_no_all_clear(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    e = mock_config_entry
    await _setup(hass, e)
    assert _state(hass, e, "binary_sensor", "any_check_down") == STATE_ON
    saved = {p: fake_api.responses.pop(p) for p in ("/api/checks", "/api/monitor64/problems")}
    await _refresh(hass, e)
    for platform, uid in (
        ("sensor", "checks_total"),
        ("sensor", "checks_down"),
        ("sensor", "monitor_problems"),
        ("binary_sensor", "any_check_down"),
        ("binary_sensor", "monitor_any_problem"),
        ("button", f"check_{hash_check_id('tok-nas')}_run"),
    ):
        assert _state(hass, e, platform, uid) == STATE_UNAVAILABLE, uid
    # Andere Module sind nicht betroffen
    assert _state(hass, e, "sensor", "cert_1_days") != STATE_UNAVAILABLE

    # Modul wieder an: nach der erneuten Prüfung sind die Werte zurück
    fake_api.responses.update(saved)
    await _refresh(hass, e, 10)
    assert _state(hass, e, "binary_sensor", "any_check_down") == STATE_ON


async def test_metrics_keep_last_value_then_go_stale(
    hass: HomeAssistant,
    fake_api: FakeNode64Api,
    mock_config_entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    e = mock_config_entry
    await _setup(hass, e)
    before = _state(hass, e, "sensor", METRIC)
    assert before not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
    with monkeypatch.context() as m:
        _fail(m, fake_api, lambda p: p == "/api/metrics", Node64ApiError(500, "x"))
        await _refresh(hass, e, FAILURES_BEFORE_STALE - 1)
        assert _state(hass, e, "sensor", METRIC) == before
        await _refresh(hass, e, 3)
        assert _state(hass, e, "sensor", METRIC) == STATE_UNAVAILABLE
        assert caplog.text.count("metrics antwortet nicht mehr") == 1  # nur einmal melden
    await _refresh(hass, e)
    assert _state(hass, e, "sensor", METRIC) == before


async def test_only_status_answers(
    hass: HomeAssistant,
    fake_api: FakeNode64Api,
    mock_config_entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Antwortet nur noch /api/status, bleibt kein alter Wert stehen – und nichts wird gelöscht."""
    e = mock_config_entry
    await _setup(hass, e)
    reg = er.async_get(hass)
    before = {x.entity_id for x in er.async_entries_for_config_entry(reg, e.entry_id)}
    with monkeypatch.context() as m:
        _fail(m, fake_api, lambda p: p != "/api/status", Node64ApiError(500, "x"))
        e.runtime_data._slow_due.clear()  # Honeypot-Statistik (sonst nur alle 5 Minuten) sofort abrufen
        await _refresh(hass, e, FAILURES_BEFORE_STALE + 3)
        alive = {
            x.unique_id.removeprefix(f"{e.entry_id}_")
            for x in er.async_entries_for_config_entry(reg, e.entry_id)
            if (s := hass.states.get(x.entity_id)) and s.state != STATE_UNAVAILABLE
        }
        assert alive == {"version", "reachable", "refresh"}
    assert {x.entity_id for x in er.async_entries_for_config_entry(reg, e.entry_id)} == before
    await _refresh(hass, e)
    assert _state(hass, e, "binary_sensor", "any_check_down") == STATE_ON


async def test_host_details_stale(
    hass: HomeAssistant,
    fake_api: FakeNode64Api,
    mock_config_entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nur die Details der Hosts fallen aus: Gäste werden nicht verfügbar, die Hosts selbst bleiben."""
    e = mock_config_entry
    await _setup(hass, e)
    prefix = f"{e.entry_id}_"
    entries = er.async_entries_for_config_entry(er.async_get(hass), e.entry_id)
    guests = [x.entity_id for x in entries if x.unique_id.startswith(f"{prefix}guest_") and not x.disabled_by]
    uids = {x.unique_id.removeprefix(prefix): x.entity_id for x in entries}
    hosts = [eid for uid, eid in uids.items() if uid.startswith("host_") and uid.endswith("_state")]
    assert guests and hosts
    with monkeypatch.context() as m:
        _fail(m, fake_api, lambda p: p.startswith("/api/monitor64/hosts/"), Node64ApiError(500, "x"))
        await _refresh(hass, e, FAILURES_BEFORE_STALE - 1)
        assert all(hass.states.get(x).state != STATE_UNAVAILABLE for x in guests)
        await _refresh(hass, e, 4)
        assert all(hass.states.get(x).state == STATE_UNAVAILABLE for x in guests)
        assert all(hass.states.get(x).state != STATE_UNAVAILABLE for x in hosts)
    await _refresh(hass, e)
    assert all(hass.states.get(x).state != STATE_UNAVAILABLE for x in guests)


async def test_metrics_endpoint_gone(
    hass: HomeAssistant,
    fake_api: FakeNode64Api,
    mock_config_entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _setup(hass, mock_config_entry)
    _fail(monkeypatch, fake_api, lambda p: p == "/api/metrics", Node64NotFound("x"))
    await _refresh(hass, mock_config_entry)
    assert _state(hass, mock_config_entry, "sensor", METRIC) == STATE_UNAVAILABLE


def test_every_uid_has_a_source() -> None:
    """Neue feste uids müssen einer Quelle zugeordnet werden (außer den drei der Node selbst)."""
    assert FIXED_UIDS - set(FIXED_SOURCES) == {"version", "reachable", "refresh"}
    assert sources_for("reachable") == ()
    assert sources_for(METRIC) == ("metrics",)
    assert sources_for("check_abc_latency") == ("checks",)
    assert sources_for("guest_abc/vm:101_cpu") == ("monitor_hosts", f"{DETAIL_ERROR}:abc")
