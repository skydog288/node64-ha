"""Tests fürs Aufräumen: Altlasten aus 0.1.0 und Einträge, die es nicht mehr gibt."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.node64 import async_remove_config_entry_device
from custom_components.node64.api import Node64ApiError
from custom_components.node64.cleanup import MISSES_BEFORE_REMOVAL, is_current_uid, parse_dynamic
from custom_components.node64.const import DOMAIN
from custom_components.node64.helpers import hash_check_id

from .conftest import ENTRY_DATA, FakeNode64Api


@pytest.mark.parametrize(
    ("uid", "expected"),
    [
        ("check_tok-nas", ("check_", "tok-nas")),
        ("check_tok_with_underscore_latency", ("check_", "tok_with_underscore")),
        ("check_abc_run", ("check_", "abc")),
        ("host_aBcDeF_gHiJkLmNo_cpu", ("host_", "aBcDeF_gHiJkLmNo")),
        ("host_NAS_Docker_problem", ("host_", "NAS_Docker")),
        ("cert_5_days", ("cert_", "5")),
        ("cert_5_renew", ("cert_", "5")),
        ("proxy_12", ("proxy_", "12")),
        ("module_dns64_switch", ("module_", "dns64")),
        ("host_x_unbekannt", None),  # unbekannte Endung
        ("proxy_hosts", None),  # feste uid, kein Proxy-Host
        ("checks_total", None),
        ("metric:node64_uptime_seconds|", None),
    ],
)
def test_parse_dynamic(uid: str, expected: tuple[str, str] | None) -> None:
    parsed = parse_dynamic(uid)
    assert (None if parsed is None else (parsed[0].prefix, parsed[1])) == expected


@pytest.mark.parametrize(
    ("uid", "current"),
    [
        ("version", True),
        ("metric:node64_uptime_seconds|", True),
        ("dns64_status:version", True),
        ("monitor_overview:counts.ok", True),
        ("host_Gateway_cpu", True),  # wird noch migriert, nicht löschen
        ("metric:go_goroutines|", False),
        ("metric:node64_cert_auto_renew|cert_id=5,name=x,source=upload", False),
        ("metric:node64_scrape_duration_seconds|", False),
        ("dns64_summary:version", False),  # Doppelung
        ("cdn64_stats:hours", False),
        ("status:link.account_id", False),
    ],
)
def test_is_current_uid(uid: str, current: bool) -> None:
    assert is_current_uid(uid) is current


async def test_legacy_entries_removed_on_upgrade(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Node64 192.0.2.15", unique_id="192.0.2.15:8080",
        data=dict(ENTRY_DATA), version=1, minor_version=2,
    )
    entry.add_to_hass(hass)
    eid = entry.entry_id
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    metrics_dev = dev_reg.async_get_or_create(config_entry_id=eid, identifiers={(DOMAIN, f"{eid}_metrics")})
    dns_dev = dev_reg.async_get_or_create(config_entry_id=eid, identifiers={(DOMAIN, f"{eid}_dns64")})

    def reg(domain: str, uid: str, device: dr.DeviceEntry, disabled: bool = False) -> str:
        return ent_reg.async_get_or_create(
            domain, DOMAIN, f"{eid}_{uid}", config_entry=entry, device_id=device.id,
            disabled_by=er.RegistryEntryDisabler.INTEGRATION if disabled else None,
        ).entity_id

    legacy = [
        reg("sensor", "metric:go_goroutines|", metrics_dev, disabled=True),
        reg("sensor", "metric:node64_scrape_duration_seconds|", metrics_dev),
        reg("sensor", "dns64_summary:version", dns_dev),
        reg("sensor", "dns64_summary:cache.hits", dns_dev, disabled=True),
    ]
    keep = [
        reg("sensor", "dns64_status:version", dns_dev),
        reg("sensor", "dns64_summary:blocklistSize", dns_dev),
    ]
    # Entität einer anderen Integration am selben Eintrag bleibt unangetastet
    foreign = ent_reg.async_get_or_create("sensor", "other", "x", config_entry=entry).entity_id

    assert await hass.config_entries.async_setup(eid)
    await hass.async_block_till_done()

    assert entry.minor_version == 4
    assert all(ent_reg.async_get(e) is None for e in legacy)
    assert all(ent_reg.async_get(e) is not None for e in keep)
    assert ent_reg.async_get(foreign) is not None
    assert hass.states.get(keep[0]).state == "1.46.0"
    # Das Sammelgerät hatte nur Altlasten und ist weg; DNS64 bleibt
    assert dev_reg.async_get(metrics_dev.id) is None
    assert dev_reg.async_get(dns_dev.id) is not None


async def _tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, times: int = 1) -> None:
    for _ in range(times):
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


def _eid(hass: HomeAssistant, entry: MockConfigEntry, domain: str, uid: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{uid}")


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_deleted_check_removed_after_grace_period(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    assert _eid(hass, e, "binary_sensor", f"check_{hash_check_id('tok-nas')}")

    fake_api.responses["/api/checks"] = [c for c in fake_api.responses["/api/checks"] if c["token"] != "tok-nas"]
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL - 1)
    assert _eid(hass, e, "binary_sensor", f"check_{hash_check_id('tok-nas')}")  # noch Schonfrist

    await _tick(hass, freezer)
    assert _eid(hass, e, "binary_sensor", f"check_{hash_check_id('tok-nas')}") is None
    assert _eid(hass, e, "sensor", f"check_{hash_check_id('tok-nas')}_latency") is None
    assert _eid(hass, e, "button", f"check_{hash_check_id('tok-nas')}_run") is None
    assert _eid(hass, e, "binary_sensor", f"check_{hash_check_id('tok-web')}")  # der andere bleibt


async def test_check_coming_back_is_recreated(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    original = fake_api.responses["/api/checks"]
    fake_api.responses["/api/checks"] = [c for c in original if c["token"] != "tok-nas"]
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL)
    assert _eid(hass, mock_config_entry, "binary_sensor", f"check_{hash_check_id('tok-nas')}") is None

    fake_api.responses["/api/checks"] = original
    await _tick(hass, freezer)
    entity_id = _eid(hass, mock_config_entry, "binary_sensor", f"check_{hash_check_id('tok-nas')}")
    assert entity_id
    assert hass.states.get(entity_id) is not None


async def test_short_absence_resets_counter(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    original = fake_api.responses["/api/checks"]
    without = [c for c in original if c["token"] != "tok-nas"]
    for _ in range(3):
        fake_api.responses["/api/checks"] = without
        await _tick(hass, freezer, MISSES_BEFORE_REMOVAL - 1)
        fake_api.responses["/api/checks"] = original
        await _tick(hass, freezer)
    assert _eid(hass, mock_config_entry, "binary_sensor", f"check_{hash_check_id('tok-nas')}")


@pytest.mark.parametrize("scenario", ["empty", "error", "missing"])
async def test_nothing_removed_without_reliable_data(
    hass: HomeAssistant,
    fake_api: FakeNode64Api,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    scenario: str,
) -> None:
    await _setup(hass, mock_config_entry)
    if scenario == "empty":
        fake_api.responses["/api/checks"] = []
    elif scenario == "missing":
        del fake_api.responses["/api/checks"]  # Modul aus -> 404
    else:
        original = fake_api.request

        async def failing(method: str, path: str, json=None, text: bool = False):
            if path == "/api/checks":
                raise Node64ApiError(500, "kaputt")
            return await original(method, path, json=json, text=text)

        fake_api.request = failing
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL + 2)
    assert _eid(hass, mock_config_entry, "binary_sensor", f"check_{hash_check_id('tok-nas')}")
    assert _eid(hass, mock_config_entry, "binary_sensor", f"check_{hash_check_id('tok-web')}")


async def test_nothing_removed_while_node_unreachable(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    from custom_components.node64.api import Node64ConnectionError

    await _setup(hass, mock_config_entry)
    fake_api.error = Node64ConnectionError("weg")
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL + 2)
    assert _eid(hass, mock_config_entry, "binary_sensor", f"check_{hash_check_id('tok-nas')}")


async def test_deleted_monitor_host_removes_device(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_config_entry)
    dev_reg = dr.async_get(hass)
    ident = (DOMAIN, f"{mock_config_entry.entry_id}_monitor64_uid-srv")
    assert dev_reg.async_get_device_by_identifier(ident, mock_config_entry.entry_id)

    fake_api.responses["/api/monitor64/hosts"] = [
        h for h in fake_api.responses["/api/monitor64/hosts"] if h["uid"] != "uid-srv"
    ]
    await _tick(hass, freezer, MISSES_BEFORE_REMOVAL)
    assert _eid(hass, mock_config_entry, "sensor", "host_uid-srv_cpu") is None
    assert dev_reg.async_get_device_by_identifier(ident, mock_config_entry.entry_id) is None
    # Gruppengerät Monitor64 bleibt
    eid = mock_config_entry.entry_id
    assert dev_reg.async_get_device_by_identifier((DOMAIN, f"{eid}_monitor64"), eid)


async def test_remove_device_in_ui(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    eid = mock_config_entry.entry_id
    dev_reg = dr.async_get(hass)

    present = dev_reg.async_get_device_by_identifier((DOMAIN, f"{eid}_monitor64_uid-srv"), eid)
    group = dev_reg.async_get_device_by_identifier((DOMAIN, f"{eid}_dns64"), eid)
    main = dev_reg.async_get_device_by_identifier((DOMAIN, eid), eid)
    gone = dev_reg.async_get_or_create(
        config_entry_id=eid, identifiers={(DOMAIN, f"{eid}_monitor64_uid-geloescht")}, name="Monitor64 Alt"
    )

    assert await async_remove_config_entry_device(hass, mock_config_entry, gone) is True
    assert await async_remove_config_entry_device(hass, mock_config_entry, present) is False
    assert await async_remove_config_entry_device(hass, mock_config_entry, group) is False
    assert await async_remove_config_entry_device(hass, mock_config_entry, main) is False
