"""Auswahl: Zugriff eines VPN64-Geräts (Heimnetz, alles über Zuhause, nur Internet …)."""
from __future__ import annotations

from collections.abc import Iterable

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Node64Error
from .coordinator import Node64ConfigEntry, Node64Coordinator
from .entity import Node64Entity, setup_discovery
from .helpers import api_error
from .security import ensure_write_allowed
from .vpn64 import ACCESS_OPTIONS, DEV, GROUP, build_vpn_selects, change_path, find_device

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: Node64ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    setup_discovery(entry, async_add_entities, _build)


def _build(c: Node64Coordinator) -> Iterable[Node64Entity]:
    yield from build_vpn_selects(c)


class VpnAccessSelect(Node64Entity, SelectEntity):
    """Was ein VPN-Gerät erreichen darf (Feld ``access``)."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:shield-account"
    _attr_options = ACCESS_OPTIONS

    def __init__(self, coordinator: Node64Coordinator, uid: str, device: DeviceInfo) -> None:
        super().__init__(coordinator, f"{DEV}{uid}_access", "vpn_device_access", GROUP, device=device)
        self._uid = uid

    @property
    def current_option(self) -> str | None:
        v = (find_device(self.coordinator.data, self._uid) or {}).get("access")
        return v if v in ACCESS_OPTIONS else None

    async def async_select_option(self, option: str) -> None:
        ensure_write_allowed(self.coordinator)
        try:
            await self.coordinator.api.request(
                "PUT", change_path("/api/vpn64/devices/{uid}", self._uid), json={"access": option}
            )
        except Node64Error as err:
            raise api_error(err) from err
        await self.coordinator.async_request_refresh()
