"""Gemeinsame Basisklassen."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.sensor import SensorEntity
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import Node64ConfigEntry, Node64Coordinator
from .sources import sources_for

# Übersetzungsschlüssel, oder (Schlüssel, Wert für {name}) bei Namen wie "{name} Antwortzeit"
type EntityKey = str | tuple[str, str]


class Node64Entity(CoordinatorEntity[Node64Coordinator]):
    """Basis: Gerät, eindeutige ID, Name."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: Node64Coordinator,
        uid: str,
        key: EntityKey,
        group: str = "node",
        sub: str | None = None,
        sub_name: str | None = None,
        device: DeviceInfo | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{uid}"
        self._sources = sources_for(uid)
        # Name kommt aus den Übersetzungen (strings.json / translations/*.json)
        if isinstance(key, tuple):
            key, placeholder = key
            self._attr_translation_placeholders = {"name": placeholder}
        self._attr_translation_key = key
        # Eigenes Gerät (z. B. Monitor64-Gast) oder das Gerät der Gruppe
        self._attr_device_info = device or coordinator.device_info(group, sub, sub_name)

    @property
    def available(self) -> bool:
        """Nur verfügbar, solange die eigene Datenquelle verlässliche Werte liefert."""
        return super().available and all(self.coordinator.source_ok(s) for s in self._sources)

    def _safe(self, fn: Callable[[dict], Any] | None) -> Any:
        if fn is None or not self.coordinator.data:
            return None
        try:
            return fn(self.coordinator.data)
        except (KeyError, TypeError, IndexError, AttributeError, ValueError):
            return None


class N64Sensor(Node64Entity, SensorEntity):
    def __init__(
        self,
        coordinator: Node64Coordinator,
        uid: str,
        key: EntityKey,
        group: str,
        value_fn: Callable[[dict], Any],
        attrs_fn: Callable[[dict], dict | None] | None = None,
        unit: str | None = None,
        device_class: Any = None,
        state_class: Any = None,
        enabled: bool = True,
        icon: str | None = None,
        sub: str | None = None,
        sub_name: str | None = None,
        category: EntityCategory | None = None,
        suggested_unit: str | None = None,
        precision: int | None = None,
        device: DeviceInfo | None = None,
    ) -> None:
        super().__init__(coordinator, uid, key, group, sub, sub_name, device)
        self._value_fn = value_fn
        self._attrs_fn = attrs_fn
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = state_class
        self._attr_entity_registry_enabled_default = enabled
        self._attr_icon = icon
        self._attr_entity_category = category
        self._attr_suggested_unit_of_measurement = suggested_unit
        self._attr_suggested_display_precision = precision

    @property
    def native_value(self) -> Any:
        return self._safe(self._value_fn)

    @property
    def extra_state_attributes(self) -> dict | None:
        return self._safe(self._attrs_fn)


class N64Binary(Node64Entity, BinarySensorEntity):
    def __init__(
        self,
        coordinator: Node64Coordinator,
        uid: str,
        key: EntityKey,
        group: str,
        value_fn: Callable[[dict], bool | None],
        attrs_fn: Callable[[dict], dict | None] | None = None,
        device_class: Any = None,
        always_available: bool = False,
        enabled: bool = True,
        sub: str | None = None,
        sub_name: str | None = None,
        category: EntityCategory | None = None,
        icon: str | None = None,
        device: DeviceInfo | None = None,
    ) -> None:
        super().__init__(coordinator, uid, key, group, sub, sub_name, device)
        self._value_fn = value_fn
        self._attrs_fn = attrs_fn
        self._attr_device_class = device_class
        self._always = always_available
        self._attr_entity_registry_enabled_default = enabled
        self._attr_entity_category = category
        self._attr_icon = icon

    @property
    def available(self) -> bool:
        return True if self._always else super().available

    @property
    def is_on(self) -> bool | None:
        return self._safe(self._value_fn)

    @property
    def extra_state_attributes(self) -> dict | None:
        return self._safe(self._attrs_fn)


def setup_discovery(
    entry: Node64ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    builder: Callable[[Node64Coordinator], Iterable[Node64Entity]],
) -> None:
    """Entitäten beim Start und bei jedem Update nachträglich erkennen und hinzufügen."""
    coordinator = entry.runtime_data
    # Gemeinsam für alle Plattformen; die Aufräum-Logik entfernt gelöschte uids
    # daraus, damit ein zurückkehrender Eintrag wieder angelegt wird.
    known = coordinator.known_uids

    @callback
    def _discover() -> None:
        if not coordinator.data:
            return
        new: list[Node64Entity] = []
        for ent in builder(coordinator):
            if ent.unique_id in known:
                continue
            known.add(ent.unique_id)
            new.append(ent)
        if new:
            async_add_entities(new)

    _discover()
    entry.async_on_unload(coordinator.async_add_listener(_discover))
