"""Tests für Setup, Datenabruf, Entitäten und Aktionen.

Diese Tests halten das *heutige* Verhalten fest. Wo es fehlerhaft ist, steht
das am Test („bekannter Fehler“) – so fällt beim Beheben sofort auf, welche
Erwartung sich ändern muss.
"""

from __future__ import annotations

from datetime import timedelta
import json

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.node64.const import DOMAIN
from custom_components.node64.helpers import hash_check_id

from .conftest import FakeNode64Api, Node64AuthError, Node64ConnectionError


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _entity_id(hass: HomeAssistant, entry: MockConfigEntry, domain: str, uid: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{uid}")
    assert entity_id, f"keine Entität für {domain} / {uid}"
    return entity_id


async def test_setup_and_unload(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert hass.services.has_service(DOMAIN, "api_call")

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    # Aktionen bleiben registriert und melden verständlich, dass keine Node geladen ist
    assert hass.services.has_service(DOMAIN, "api_call")


async def test_setup_retry_when_unreachable(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    fake_api.error = Node64ConnectionError("weg")
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_auth_failed_starts_reauth(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    fake_api.error = Node64AuthError("nein")
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)


async def test_devices(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    await _setup(hass, mock_config_entry)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), mock_config_entry.entry_id)
    main = next(d for d in devices if (DOMAIN, mock_config_entry.entry_id) in d.identifiers)
    assert main.sw_version == "1.7.16"
    assert main.manufacturer == "ipv64.net"
    assert main.configuration_url == "http://192.0.2.15:8080"
    # Gäste (VMs, LXCs) hängen an ihrem Monitor64-Host, alle anderen Geräte an der Node
    guest_prefix = f"{mock_config_entry.entry_id}_guest_"
    guests = [d for d in devices if any(i.startswith(guest_prefix) for _d, i in d.identifiers)]
    host = next(d for d in devices if (DOMAIN, f"{mock_config_entry.entry_id}_monitor64_uid-srv") in d.identifiers)
    assert guests
    assert all(d.via_device_id == host.id for d in guests)
    # VPN64-Geräte (Handy, Laptop …) hängen an ihrem VPN-Server
    vpn_prefix = f"{mock_config_entry.entry_id}_vpndev_"
    vpn = [d for d in devices if any(i.startswith(vpn_prefix) for _d, i in d.identifiers)]
    server = next(d for d in devices if (DOMAIN, f"{mock_config_entry.entry_id}_vpn64_srv_srv1") in d.identifiers)
    assert vpn
    assert all(d.via_device_id == server.id for d in vpn)
    assert all(d.via_device_id == main.id for d in devices if d.id != main.id and d not in guests + vpn)

    dns = next(d for d in devices if d.name == "Node64 192.0.2.15 DNS64")
    assert dns.sw_version == "1.46.0"  # Version des Moduls
    assert dns.configuration_url == "http://192.0.2.15:8080/dns64"
    # Metriken hängen an ihrem Modul, das Sammelgerät "Prometheus-Metriken" gibt es nicht mehr
    assert not any(d.name.endswith("Prometheus-Metriken") for d in devices)


async def test_core_entities(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry

    assert hass.states.get(_entity_id(hass, e, "sensor", "version")).state == "1.7.16"
    assert hass.states.get(_entity_id(hass, e, "binary_sensor", "reachable")).state == STATE_ON

    # Module: läuft / Fehler / Schalter
    assert hass.states.get(_entity_id(hass, e, "binary_sensor", "module_dns64_running")).state == STATE_ON
    assert hass.states.get(_entity_id(hass, e, "binary_sensor", "module_honeypot_running")).state == STATE_OFF
    assert hass.states.get(_entity_id(hass, e, "binary_sensor", "module_honeypot_problem")).state == STATE_ON
    assert hass.states.get(_entity_id(hass, e, "switch", "module_dns64_switch")).state == STATE_ON

    # Feste Liste aus JSON-Endpunkten
    assert hass.states.get(_entity_id(hass, e, "sensor", "dns64_summary:blocklistSize")).state == "1227393"
    assert hass.states.get(_entity_id(hass, e, "sensor", "dns64_summary:summary.clients")).state == "33"
    upstream = hass.states.get(_entity_id(hass, e, "sensor", "dns64_summary:summary.avgUpstreamMs"))
    assert upstream.attributes["unit_of_measurement"] == "ms"
    assert hass.states.get(_entity_id(hass, e, "sensor", "dyndns_status:ipv4.ip")).state == "198.51.100.7"
    assert hass.states.get(_entity_id(hass, e, "sensor", "dyndns_status:ipv6.ip")).state == STATE_UNKNOWN
    assert hass.states.get(_entity_id(hass, e, "binary_sensor", "cdn64_stats:decoy_active")).state == STATE_ON
    assert hass.states.get(_entity_id(hass, e, "binary_sensor", "dns64_status:blocking.paused")).state == STATE_OFF

    # Zertifikate: Name aus "names", Ablaufdatum als Zeitstempel
    days = hass.states.get(_entity_id(hass, e, "sensor", "cert_5_days"))
    assert days.attributes["unit_of_measurement"] == "d"
    assert days.attributes["issuer"] == "Test CA"
    assert days.attributes["friendly_name"] == "Node64 192.0.2.15 Certificates *.example.org remaining validity"
    expires = hass.states.get(_entity_id(hass, e, "sensor", "cert_5_expires"))
    assert expires.state == "2027-01-20T17:43:19+00:00"
    assert expires.attributes["device_class"] == "timestamp"

    # Metriken der festen Liste
    disk = hass.states.get(_entity_id(hass, e, "sensor", "metric:node64_data_disk_free_bytes|"))
    assert disk.attributes["device_class"] == "data_size"
    assert disk.attributes["unit_of_measurement"] == "GB"  # angezeigte Einheit
    hits = hass.states.get(_entity_id(hass, e, "sensor", "metric:node64_dns64_cache_hits_total|"))
    assert hits.state == "42592"  # ganze Zahl ohne ".0"
    assert hits.attributes["state_class"] == "total_increasing"
    started = hass.states.get(_entity_id(hass, e, "sensor", "metric:node64_start_time_seconds|"))
    assert started.attributes["device_class"] == "timestamp"
    assert started.state.startswith("2026-12-04T")
    # 0 = "noch nie" -> unbekannt statt 1970
    never = hass.states.get(_entity_id(hass, e, "sensor", "metric:node64_honeypot_report_last_success_timestamp|"))
    assert never.state == STATE_UNKNOWN
    # neue Gruppen bekommen eigene Geräte
    assert hass.states.get(_entity_id(hass, e, "sensor", "metric:node64_ipam64_unknown_devices|")).state == "25"


async def test_only_fixed_list(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    """Nur noch Sensoren der festen Liste – keine automatisch erzeugten mehr."""
    await _setup(hass, mock_config_entry)
    reg = er.async_get(hass)
    e = mock_config_entry

    def exists(domain: str, uid: str) -> bool:
        return reg.async_get_entity_id(domain, DOMAIN, f"{e.entry_id}_{uid}") is not None

    assert not exists("sensor", "metric:node64_cert_auto_renew|cert_id=5,name=*.example.org,source=upload")
    assert not exists("sensor", "metric:node64_dns64_queries_total|result=blocked")
    assert not exists("sensor", "metric:go_goroutines|")
    assert not exists("sensor", "metric:node64_query_duration_seconds_bucket|le=0.1")
    assert not exists("sensor", "status:link.account_id")
    assert not exists("sensor", "cdn64_stats:hours")
    # Metrik fehlt in /api/metrics -> kein Sensor
    assert not exists("sensor", "metric:node64_database_bytes|")

    # Standardmäßig aus: selten gebrauchte Werte
    assert reg.async_get(_entity_id(hass, e, "sensor", "dns64_summary:uptimeSeconds")).disabled
    assert not reg.async_get(_entity_id(hass, e, "sensor", "metric:node64_uptime_seconds|")).disabled


async def test_many_metrics_are_not_cut_off(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    """Früher wurden nach 600 Messwerten alle weiteren Metriken verworfen."""
    filler = "".join(f'node64_monitor_value{{host="h{i}"}} {i}\n' for i in range(1500))
    fake_api.metrics = filler + fake_api.metrics
    await _setup(hass, mock_config_entry)
    state = hass.states.get(_entity_id(hass, mock_config_entry, "sensor", "metric:node64_dns64_up|"))
    assert state.state == "1"


async def test_healthchecks(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    """Node64 liefert den Check-Zustand verschachtelt (state.state) – wird jetzt erkannt."""
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    assert hass.states.get(_entity_id(hass, e, "sensor", "checks_total")).state == "2"
    assert hass.states.get(_entity_id(hass, e, "sensor", "checks_down")).state == "1"
    assert hass.states.get(_entity_id(hass, e, "sensor", "checks_up")).state == "1"
    assert hass.states.get(_entity_id(hass, e, "binary_sensor", "any_check_down")).state == STATE_ON

    nas = hass.states.get(_entity_id(hass, e, "binary_sensor", f"check_{hash_check_id('tok-nas')}"))
    assert nas.state == STATE_OFF  # Verbindung = aus
    assert nas.attributes["last_message"] == "0/3 replies"
    web = hass.states.get(_entity_id(hass, e, "binary_sensor", f"check_{hash_check_id('tok-web')}"))
    assert web.state == STATE_ON
    latency = hass.states.get(_entity_id(hass, e, "sensor", f"check_{hash_check_id('tok-web')}_latency"))
    assert latency.state == "3.9"
    assert latency.attributes["unit_of_measurement"] == "ms"


async def test_paused_check_is_unknown(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    fake_api.responses["/api/checks"][1]["paused"] = True
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    nas = _entity_id(hass, e, "binary_sensor", f"check_{hash_check_id('tok-nas')}")
    assert hass.states.get(nas).state == STATE_UNKNOWN
    assert hass.states.get(_entity_id(hass, e, "sensor", "checks_down")).state == "0"


async def test_monitor64_hosts_by_uid(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    """Zwei Hosts namens "Gateway" (SNMP + UniFi) bekommen je ein eigenes Gerät."""
    await _setup(hass, mock_config_entry)
    e = mock_config_entry
    devices = {d.name for d in dr.async_entries_for_config_entry(dr.async_get(hass), e.entry_id)}
    assert {"Monitor64 Gateway (snmp)", "Monitor64 Gateway (unifi)", "Monitor64 Server"} <= devices

    assert hass.states.get(_entity_id(hass, e, "sensor", "host_uid-gw-snmp_state")).state == "ok"
    assert hass.states.get(_entity_id(hass, e, "sensor", "host_uid-gw-unifi_state")).state == "warn"
    assert hass.states.get(_entity_id(hass, e, "binary_sensor", "host_uid-gw-unifi_problem")).state == STATE_ON
    cpu = hass.states.get(_entity_id(hass, e, "sensor", "host_uid-gw-snmp_cpu"))
    assert cpu.state == "33.35"
    assert cpu.attributes["unit_of_measurement"] == "%"
    assert hass.states.get(_entity_id(hass, e, "sensor", "host_uid-srv_disk")).state == "18.86"
    assert hass.states.get(_entity_id(hass, e, "sensor", "monitor_hosts")).state == "3"


async def test_proxy64_hosts(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    state = hass.states.get(_entity_id(hass, mock_config_entry, "binary_sensor", "proxy_2"))
    assert state.state == STATE_ON
    assert state.attributes["friendly_name"].endswith("app.example.org")


async def test_unreachable_after_setup(
    hass: HomeAssistant,
    fake_api: FakeNode64Api,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry)
    version = _entity_id(hass, mock_config_entry, "sensor", "version")
    reachable = _entity_id(hass, mock_config_entry, "binary_sensor", "reachable")

    fake_api.error = Node64ConnectionError("weg")
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(version).state == STATE_UNAVAILABLE
    assert hass.states.get(reachable).state == STATE_OFF  # bleibt verfügbar, zeigt "aus"


async def test_new_items_are_discovered(
    hass: HomeAssistant,
    fake_api: FakeNode64Api,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, mock_config_entry)
    fake_api.responses["/api/certs"].append(
        {"id": 9, "names": ["neu.example.org"], "issuer": "Test CA", "not_after": "2027-06-01T00:00:00Z"}
    )
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(_entity_id(hass, mock_config_entry, "sensor", "cert_9_days")) is not None


async def test_missing_module_is_skipped(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    del fake_api.responses["/api/dyndns/status"]
    await _setup(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert "dyndns_status" in mock_config_entry.runtime_data.data["_missing"]


async def test_buttons_and_switch_call_api(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    e = mock_config_entry

    await hass.services.async_call(
        "button", "press", {"entity_id": _entity_id(hass, e, "button", f"check_{hash_check_id('tok-nas')}_run")},
        blocking=True,
    )
    await hass.services.async_call(
        "button", "press", {"entity_id": _entity_id(hass, e, "button", "cert_5_renew")}, blocking=True
    )
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": _entity_id(hass, e, "switch", "module_dns64_switch")}, blocking=True
    )

    posts = [(m, p) for m, p, _ in fake_api.calls if m == "POST"]
    assert ("POST", "/api/checks/tok-nas/run") in posts
    assert ("POST", "/api/certs/5/renew") in posts
    assert ("POST", "/api/modules/dns64/disable") in posts


async def test_service_api_call(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    result = await hass.services.async_call(
        DOMAIN, "api_call", {"method": "GET", "path": "/api/version"}, blocking=True, return_response=True
    )
    assert result == {"data": {"hostname": "abcdef123456", "started_at": "2026-12-04T08:43:58.449606657Z",
                               "version": "1.7.16"}}

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "api_call", {"method": "GET", "path": "/etc/passwd"}, blocking=True, return_response=True
        )
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "api_call", {"method": "GET", "path": "/api/version", "config_entry_id": "gibtsnicht"},
            blocking=True, return_response=True,
        )


async def test_service_dns64_pause_resume(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(DOMAIN, "dns64_pause", {"minutes": 5}, blocking=True)
    await hass.services.async_call(DOMAIN, "dns64_resume", {}, blocking=True)
    assert ("POST", "/api/dns64/pause", {"minutes": 5, "seconds": 300}) in fake_api.calls
    assert ("DELETE", "/api/dns64/pause", None) in fake_api.calls


async def test_diagnostics_redacts_secrets(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    from custom_components.node64.diagnostics import async_get_config_entry_diagnostics

    await _setup(hass, mock_config_entry)
    hass.config_entries.async_update_entry(mock_config_entry, options={"diagnostic_details": True})
    diag = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    assert diag["entry"]["api_key"] == "**REDACTED**"
    assert all(c["token"] == "**REDACTED**" for c in diag["rohdaten"]["checks"])
    assert diag["entry"]["host"] == "**REDACTED**"
    assert all(h["address"] == "**REDACTED**" for h in diag["rohdaten"]["monitor_hosts"])
    assert diag["rohdaten"]["dyndns_status"]["ipv4"]["ip"] == "**REDACTED**"
    assert diag["rohdaten"]["version"]["hostname"] == "**REDACTED**"
    assert diag["rohdaten"]["dns64_status"]["router"] == "**REDACTED**"
    assert all(c["names"] == "**REDACTED**" for c in diag["rohdaten"]["certs"])
    # Nur gezielte Felder: Namen und Zustände bleiben lesbar
    assert diag["rohdaten"]["monitor_hosts"][0]["name"] == "Gateway"
    assert "node64_uptime_seconds" in diag["metriken_auszug"]


async def test_diagnostics_hides_domains_and_hosts(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    """Die Diagnose wird öffentlich an Issues gehängt: keine Domains, Hosts oder Fehlertexte."""
    from custom_components.node64.diagnostics import async_get_config_entry_diagnostics

    await _setup(hass, mock_config_entry)
    hass.config_entries.async_update_entry(mock_config_entry, options={"diagnostic_details": True})
    coord = mock_config_entry.runtime_data
    coord.errors = {
        "dyndns_status": "Node64ConnectionError: Cannot connect to host node.example.org:8080 ssl:False",
        "monitor_host_detail:1": "Node64ApiError: (500, 'Fehler bei 192.0.2.15')",
    }
    diag = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    text = json.dumps(diag)
    assert "example.org" not in text
    assert "192.0.2.15" not in text
    assert diag["fehler"] == {"dyndns_status": "Node64ConnectionError", "monitor_host_detail:1": "Node64ApiError"}
    # Metriknamen und Zahlen bleiben lesbar, harmlose Labels auch
    metrics = diag["metriken_auszug"]
    assert 'node64_cert_auto_renew{cert_id="**REDACTED**",name="**REDACTED**",source="**REDACTED**"} 0' in metrics
    assert 'node64_dns64_queries_total{result="blocked"} 19433' in metrics
    assert "node64_uptime_seconds 104802.46" in metrics


def test_redact_metrics_edge_cases() -> None:
    from custom_components.node64.diagnostics import METRICS_EXCERPT, redact_metrics

    # Unsauberer Label-Block wird komplett geschwärzt
    assert redact_metrics('m{name="a"b",x} 1') == "m{**REDACTED**} 1"
    # Escapete Anführungszeichen und Klammern im Wert
    assert redact_metrics('m{name="x\\"}y.example.org"} 2') == 'm{name="**REDACTED**"} 2'
    # Erst schwärzen, dann auf ganze Zeilen kürzen
    long = "\n".join(f'm{{name="host{i}.example.org"}} {i}' for i in range(500))
    out = redact_metrics(long)
    assert len(out) <= METRICS_EXCERPT
    assert "example.org" not in out
    assert all(line.endswith(tuple("0123456789")) for line in out.splitlines())
