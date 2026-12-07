"""Schalter: Node64-Module ein-/ausschalten."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Node64Error
from .const import DOMAIN
from .coordinator import Node64Coordinator
from .entity import Node64Entity, setup_discovery
from .helpers import as_list, find_module, module_name


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    setup_discovery(entry, async_add_entities, _build)


def _build(c: Node64Coordinator) -> Iterable[Node64Entity]:
    for mod in as_list(c.data.get("modules"), "modules"):
        name = module_name(mod)
        if name and isinstance(mod.get("enabled"), bool):
            yield ModuleSwitch(c, name)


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
        try:
            await self.coordinator.api.post(f"/api/modules/{quote(self._module, safe='')}/{action}")
        except Node64Error as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="module_error",
                translation_placeholders={"module": self._module, "error": str(err)},
            ) from err
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set("enable")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set("disable")
