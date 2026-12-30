"""Schalter: Node64-Module sowie VPN64-Server, -Geräte und -Client-Verbindungen ein-/ausschalten."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Node64Error
from .coordinator import Node64ConfigEntry, Node64Coordinator
from .entity import Node64Entity, setup_discovery
from .helpers import api_error, as_list, find_module, module_name
from .security import ensure_write_allowed
from .vpn64 import GROUP as VPN64, build_vpn_switches, change_path

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: Node64ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    setup_discovery(entry, async_add_entities, _build)


def _build(c: Node64Coordinator) -> Iterable[Node64Entity]:
    for mod in as_list(c.data.get("modules"), "modules"):
        name = module_name(mod)
        if name and isinstance(mod.get("enabled"), bool):
            yield ModuleSwitch(c, name)
    yield from build_vpn_switches(c)


class ModuleSwitch(Node64Entity, SwitchEntity):
    _attr_icon = "mdi:puzzle"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Node64Coordinator, module: str) -> None:
        super().__init__(coordinator, f"module_{module}_switch", ("module", module), "node")
        self._module = module

    @property
    def is_on(self) -> bool | None:
        m = find_module(self.coordinator.data, self._module)
        return m.get("enabled") if m else None

    async def _set(self, action: str) -> None:
        ensure_write_allowed(self.coordinator)
        try:
            await self.coordinator.api.post(f"/api/modules/{quote(self._module, safe='')}/{action}")
        except Node64Error as err:
            raise api_error(err) from err
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set("enable")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set("disable")


class VpnEnableSwitch(Node64Entity, SwitchEntity):
    """VPN-Server, -Gerät oder Client-Verbindung aktiv (``PUT`` mit nur ``enabled``)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: Node64Coordinator,
        kind: tuple[str, str, Any, str],
        uid: str,
        device: DeviceInfo,
    ) -> None:
        prefix, path, find, key = kind
        super().__init__(coordinator, f"{prefix}{uid}_switch", key, VPN64, device=device)
        self._path = change_path(path, uid)
        self._find = find
        self._uid = uid

    @property
    def is_on(self) -> bool | None:
        v = (self._find(self.coordinator.data, self._uid) or {}).get("enabled")
        return v if isinstance(v, bool) else None

    async def _set(self, on: bool) -> None:
        ensure_write_allowed(self.coordinator)
        try:
            await self.coordinator.api.request("PUT", self._path, json={"enabled": on})
        except Node64Error as err:
            raise api_error(err) from err
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
