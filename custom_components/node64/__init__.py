"""Node64 – Home-Assistant-Integration für den Homelab-Container von ipv64.net."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import Node64Api
from .areas import async_setup_inheritance
from .cleanup import (
    StaleEntryCleaner,
    guest_device_is_stale,
    host_device_is_stale,
    remove_push_buttons,
    vpn_device_is_stale,
)
from .const import (
    CONF_API_KEY,
    CONF_INHERIT_AREA,
    CONF_READ_ONLY,
    CONF_SSL,
    CONF_VERIFY_SSL,
    DEFAULT_INHERIT_AREA,
    DOMAIN,
)
from .coordinator import Node64ConfigEntry, Node64Coordinator
from .helpers import first
from .migration import async_migrate_entry, async_migrate_monitor_hosts
from .services import async_setup_services
from .wargames import async_setup_frontend, async_setup_websocket

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "async_migrate_entry",
    "async_remove_config_entry_device",
    "async_setup",
    "async_setup_entry",
    "async_unload_entry",
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.SWITCH, Platform.SELECT, Platform.BUTTON]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Aktionen, WebSocket-Befehl und WARgames-Karte einmal registrieren – sie bleiben, auch ohne geladene Node."""
    async_setup_services(hass)
    async_setup_websocket(hass)
    await async_setup_frontend(hass)
    return True


def _bind_to_node(hass: HomeAssistant, entry: Node64ConfigEntry, coordinator: Node64Coordinator) -> None:
    """Unique-ID von "Host:Port" (bis 0.3.0) auf die Kennung der Node umstellen."""
    node_id = first(first((coordinator.data or {}).get("status"), "node"), "id")
    if not node_id or entry.unique_id == str(node_id):
        return
    if any(e.unique_id == str(node_id) for e in hass.config_entries.async_entries(DOMAIN) if e is not entry):
        _LOGGER.warning("Node64: Node %s ist doppelt eingerichtet – Unique-ID bleibt %s", node_id, entry.unique_id)
        return
    hass.config_entries.async_update_entry(entry, unique_id=str(node_id))


async def async_setup_entry(hass: HomeAssistant, entry: Node64ConfigEntry) -> bool:
    session = async_get_clientsession(hass, verify_ssl=entry.data.get(CONF_VERIFY_SSL, False))
    api = Node64Api(
        session,
        entry.data[CONF_HOST],
        entry.data[CONF_PORT],
        entry.data[CONF_API_KEY],
        entry.data.get(CONF_SSL, False),
        read_only=entry.options.get(CONF_READ_ONLY, False),
    )
    coordinator = Node64Coordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    _bind_to_node(hass, entry, coordinator)
    async_migrate_monitor_hosts(hass, entry, coordinator.data.get("monitor_hosts"))
    remove_push_buttons(hass, entry, coordinator)

    # Vor dem Anlegen der Geräte: neue Geräte erben Bereich und Labels (Option)
    if entry.options.get(CONF_INHERIT_AREA, DEFAULT_INHERIT_AREA):
        entry.async_on_unload(async_setup_inheritance(hass, entry))

    # Haupt-Gerät zuerst anlegen, damit die Untergeräte darauf verweisen können
    coordinator.register_device("node")

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    cleaner = StaleEntryCleaner(hass, entry, coordinator)
    entry.async_on_unload(coordinator.async_add_listener(cleaner.async_check))
    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: Node64ConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Löschen in der Oberfläche erlauben – nur für Monitor64-Hosts, -Gäste und VPN64-Geräte, die es nicht mehr gibt."""
    if entry.state is not ConfigEntryState.LOADED:
        return False  # ohne aktuelle Daten lässt sich nicht entscheiden
    coordinator = entry.runtime_data
    if not (
        host_device_is_stale(coordinator, entry, device)
        or guest_device_is_stale(coordinator, entry, device)
        or vpn_device_is_stale(coordinator, entry, device)
    ):
        return False
    # HA löscht gleich die Entitäten des Geräts; taucht es wieder auf, sollen sie neu entstehen
    for ent in er.async_entries_for_device(er.async_get(hass), device.id, include_disabled_entities=True):
        coordinator.known_uids.discard(ent.unique_id)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: Node64ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
