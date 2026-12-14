"""Tests für die Netzsuche und die Zeroconf-Erkennung."""

from __future__ import annotations

from ipaddress import ip_address
from unittest.mock import patch

import aiohttp
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.node64.const import CONF_API_KEY, CONF_SSL, DOMAIN
from custom_components.node64.discovery import FoundNode, async_candidate_hosts, async_probe

from .conftest import ENTRY_DATA, FakeNode64Api, assert_api_key_hidden

LOGIN_PAGE = "<!doctype html><title>Anmelden · Node64</title>"
HEALTH = {"status": "ok", "version": "1.7.16"}
NODE_ID = "NodeIdForTests000000000000000000"


# --- Erkennung einer einzelnen Adresse -------------------------------------


async def test_probe_https(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get("https://192.0.2.15:8080/api/health", json=HEALTH)
    aioclient_mock.get("https://192.0.2.15:8080/login", text=LOGIN_PAGE)
    found = await async_probe(async_get_clientsession(hass), "192.0.2.15")
    assert found == FoundNode("192.0.2.15", 8080, True, "1.7.16")


async def test_probe_http_only(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get("https://192.0.2.15:8080/api/health", exc=aiohttp.ClientError())
    aioclient_mock.get("http://192.0.2.15:8080/api/health", json=HEALTH)
    aioclient_mock.get("http://192.0.2.15:8080/login", text=LOGIN_PAGE)
    found = await async_probe(async_get_clientsession(hass), "192.0.2.15")
    assert found is not None and found.ssl is False


@pytest.mark.parametrize(
    ("health", "login"),
    [
        ({"status": "ok"}, LOGIN_PAGE),  # keine Version
        (HEALTH, "<title>Irgendein Router</title>"),  # anderes Gerät mit /api/health
        ("kein json", LOGIN_PAGE),
    ],
)
async def test_probe_rejects_other_devices(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, health: object, login: str
) -> None:
    for scheme in ("https", "http"):
        if isinstance(health, dict):
            aioclient_mock.get(f"{scheme}://192.0.2.20:8080/api/health", json=health)
        else:
            aioclient_mock.get(f"{scheme}://192.0.2.20:8080/api/health", text=health)
        aioclient_mock.get(f"{scheme}://192.0.2.20:8080/login", text=login)
    assert await async_probe(async_get_clientsession(hass), "192.0.2.20") is None


async def test_probe_needs_login_page_without_redirect(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    for scheme in ("https", "http"):
        aioclient_mock.get(f"{scheme}://192.0.2.21:8080/api/health", status=401)
    assert await async_probe(async_get_clientsession(hass), "192.0.2.21") is None


# --- Welche Adressen werden geprüft ----------------------------------------


def _adapter(addresses: list[tuple[str, int]], enabled: bool = True) -> dict:
    return {
        "name": "eth0", "index": 1, "enabled": enabled, "auto": True, "default": True,
        "ipv4": [{"address": a, "network_prefix": p} for a, p in addresses], "ipv6": [],
    }


async def test_candidate_hosts(hass: HomeAssistant) -> None:
    adapters = [
        _adapter([("198.51.100.100", 24), ("127.0.0.1", 8)]),
        _adapter([("10.1.2.3", 16)]),  # großes Netz -> nur das /24 drumherum
        _adapter([("172.16.0.5", 24)], enabled=False),
    ]
    with patch("custom_components.node64.discovery.network.async_get_adapters", return_value=adapters):
        hosts = await async_candidate_hosts(hass)
    assert "198.51.100.15" in hosts
    assert "198.51.100.100" not in hosts  # Home Assistant selbst
    assert "10.1.2.200" in hosts and "10.1.3.1" not in hosts
    assert not any(h.startswith(("127.", "172.16.")) for h in hosts)
    assert "10.1.2.3" not in hosts
    assert len(hosts) == 253 + 253  # je /24 ohne Netz-, Broadcast- und eigene Adresse


# --- Einrichtungsdialog ----------------------------------------------------


async def _scan_flow(hass: HomeAssistant, found: list[FoundNode]):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    with patch("custom_components.node64.config_flow.async_scan", return_value=found):
        return await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "scan"})


async def test_scan_select_and_create(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    found = [FoundNode("192.0.2.15", 8080, True, "1.7.16"), FoundNode("192.0.2.16", 8080, False, "1.7.10")]
    result = await _scan_flow(hass, found)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "scan"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"node": "192.0.2.15:8080"})
    assert result["step_id"] == "credentials"
    assert result["description_placeholders"] == {"host": "192.0.2.15:8080"}
    assert_api_key_hidden(result)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "node64_key"})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["host"] == "192.0.2.15"
    assert result["data"][CONF_SSL] is True  # aus der Suche übernommen
    assert result["result"].unique_id == NODE_ID


async def test_scan_nothing_found_falls_back_to_manual(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    result = await _scan_flow(hass, [])
    assert result["step_id"] == "manual"
    assert result["errors"] == {"base": "no_nodes_found"}


async def test_scan_hides_configured_nodes(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id=NODE_ID, data=dict(ENTRY_DATA), minor_version=3).add_to_hass(hass)
    result = await _scan_flow(hass, [FoundNode("192.0.2.15", 8080, True, "1.7.16")])
    assert result["step_id"] == "manual"
    assert result["errors"] == {"base": "no_nodes_found"}


async def test_scan_wrong_key(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    from custom_components.node64.api import Node64AuthError

    result = await _scan_flow(hass, [FoundNode("192.0.2.15", 8080, True, "1.7.16")])
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"node": "192.0.2.15:8080"})
    fake_api.error = Node64AuthError("nein")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "falsch"})
    assert result["step_id"] == "credentials"
    assert result["errors"] == {"base": "invalid_auth"}


# --- Zeroconf (_node64._tcp) -----------------------------------------------


def _zc(host: str = "192.0.2.15", **props: str) -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address=ip_address(host), ip_addresses=[ip_address(host)], hostname="node64.local.",
        name="NODE64._node64._tcp.local.", port=8080, type="_node64._tcp.local.", properties=props,
    )


async def test_zeroconf_new_node(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=_zc(id=NODE_ID, name="NODE64", https="1")
    )
    assert result["step_id"] == "credentials"
    flows = hass.config_entries.flow.async_progress()
    assert flows[0]["context"]["title_placeholders"] == {"name": "NODE64"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "node64_key"})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == NODE_ID


async def test_zeroconf_known_node_updates_address(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=NODE_ID, data=dict(ENTRY_DATA), minor_version=3)
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=_zc("192.0.2.77", id=NODE_ID)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data["host"] == "192.0.2.77"  # neue IP übernommen


async def test_zeroconf_keeps_hostname(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    """Ein eingetragener Hostname bleibt; nur der Port wird übernommen."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=NODE_ID, data={**ENTRY_DATA, "host": "node64.lan", "port": 8443}, minor_version=3
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=_zc("192.0.2.77", id=NODE_ID)
    )
    assert result["reason"] == "already_configured"
    assert entry.data["host"] == "node64.lan"
    assert entry.data["port"] == 8080


async def test_zeroconf_without_id_matches_address(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id="x", data=dict(ENTRY_DATA), minor_version=3).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=_zc("192.0.2.15")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_ipv6_ignored(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=_zc("2001:db8::15", id=NODE_ID)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_ipv4"
