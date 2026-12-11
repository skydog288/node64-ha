"""Node64 im lokalen Netz finden.

Neuere Nodes kündigen sich per Zeroconf an (``_node64._tcp``, siehe config_flow.py).
Für ältere Nodes und Netze ohne mDNS gibt es diese Suche auf Knopfdruck im
Einrichtungsdialog: Sie prüft die IPv4-Netze, an denen Home Assistant hängt
(höchstens das /24 um die eigene Adresse), auf dem Node64-Port.

Als Node64 gilt ein Gerät nur, wenn *beides* passt:
1. ``/api/health`` antwortet ohne Anmeldung mit JSON samt ``version`` und
2. die Login-Seite nennt sich "Node64".
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import ipaddress
import logging

import aiohttp
from homeassistant.components import network
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DEFAULT_PORT

_LOGGER = logging.getLogger(__name__)

PROBE_TIMEOUT = 2.0
MAX_PARALLEL = 64
MAX_HOSTS = 1024  # Obergrenze über alle Netze


@dataclass(frozen=True)
class FoundNode:
    host: str
    port: int
    ssl: bool
    version: str


async def async_candidate_hosts(hass: HomeAssistant) -> list[str]:
    """Adressen im eigenen Netz (je Adapter höchstens /24), ohne Home Assistant selbst."""
    hosts: list[str] = []
    own: set[str] = set()
    for adapter in await network.async_get_adapters(hass):
        if not adapter["enabled"]:
            continue
        for addr in adapter["ipv4"]:
            own.add(addr["address"])
            ip = ipaddress.IPv4Address(addr["address"])
            if ip.is_loopback or ip.is_link_local:
                continue
            prefix = max(int(addr["network_prefix"]), 24)
            net = ipaddress.IPv4Network(f"{ip}/{prefix}", strict=False)
            hosts.extend(str(h) for h in net.hosts())
    unique = [h for h in dict.fromkeys(hosts) if h not in own]
    return unique[:MAX_HOSTS]


async def async_probe(session: aiohttp.ClientSession, host: str, port: int = DEFAULT_PORT) -> FoundNode | None:
    """Ist unter host:port eine Node64? HTTPS zuerst, dann HTTP."""
    for scheme in ("https", "http"):
        base = f"{scheme}://{host}:{port}"
        try:
            async with asyncio.timeout(PROBE_TIMEOUT):
                async with session.get(f"{base}/api/health", ssl=False, allow_redirects=False) as resp:
                    if resp.status != 200:
                        continue
                    health = await resp.json(content_type=None)
                if not isinstance(health, dict) or not health.get("version"):
                    continue
                async with session.get(f"{base}/login", ssl=False, allow_redirects=False) as resp:
                    page = await resp.text() if resp.status == 200 else ""
        except (aiohttp.ClientError, TimeoutError, ValueError, UnicodeDecodeError):
            continue
        if "Node64" in page:
            return FoundNode(host, port, scheme == "https", str(health["version"]))
    return None


async def async_scan(hass: HomeAssistant, port: int = DEFAULT_PORT) -> list[FoundNode]:
    hosts = await async_candidate_hosts(hass)
    session = async_get_clientsession(hass, verify_ssl=False)
    sem = asyncio.Semaphore(MAX_PARALLEL)

    async def probe(host: str) -> FoundNode | None:
        async with sem:
            return await async_probe(session, host, port)

    results = await asyncio.gather(*(probe(h) for h in hosts))
    found = [r for r in results if r is not None]
    _LOGGER.debug("Node64-Suche: %s Adressen geprüft, %s Nodes gefunden", len(hosts), len(found))
    return sorted(found, key=lambda n: ipaddress.IPv4Address(n.host))
