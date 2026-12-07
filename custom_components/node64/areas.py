"""Bereich und Labels an neue Geräte weitergeben (Option ``inherit_area``).

Home Assistant gibt den Bereich eines Geräts nicht an Geräte darunter weiter und
bietet keine Aktion, mit der eine Automation einem Gerät einen Bereich zuweist.
Ist die Option an, übernimmt ein *neu angelegtes* Gerät dieser Node Bereich und
Labels vom nächsten übergeordneten Gerät (``via_device_id``), das welche hat: ein
Gast von seinem Proxmox-Host, ein Host von der Node.

Nur beim Anlegen und nur, was am neuen Gerät noch leer ist – was der Benutzer
später von Hand ändert, wird nie überschrieben. Labels am Gerät genügen: Aktionen
mit einem Label als Ziel erreichen auch die Entitäten der Geräte mit diesem Label.
"""

from __future__ import annotations

from collections.abc import Callable
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

_LOGGER = logging.getLogger(__name__)

MAX_DEPTH = 5  # Node -> Host -> Gast; Schutz gegen Schleifen


def inherited(dev_reg: dr.DeviceRegistry, device: dr.DeviceEntry) -> tuple[str | None, set[str]]:
    """(Bereich, Labels) des nächsten übergeordneten Geräts, das welche hat."""
    area: str | None = None
    labels: set[str] = set()
    parent_id = device.via_device_id
    for _ in range(MAX_DEPTH):
        if parent_id is None or (area is not None and labels):
            break
        parent = dev_reg.async_get(parent_id)
        if parent is None:
            break
        if area is None and parent.area_id:
            area = parent.area_id
        if not labels and parent.labels:
            labels = set(parent.labels)
        parent_id = parent.via_device_id
    return area, labels


@callback
def apply_inherited(hass: HomeAssistant, entry: ConfigEntry, device_id: str) -> bool:
    """Bereich und Labels vom übergeordneten Gerät setzen, wo am Gerät nichts steht."""
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get(device_id)
    if device is None or entry.entry_id not in device.config_entries:
        return False
    area, labels = inherited(dev_reg, device)
    changes: dict[str, Any] = {}
    if device.area_id is None and area is not None:
        changes["area_id"] = area
    if not device.labels and labels:
        changes["labels"] = labels
    if not changes:
        return False
    _LOGGER.debug("Node64: %s übernimmt %s", device.name, changes)
    dev_reg.async_update_device(device.id, **changes)
    return True


@callback
def async_setup_inheritance(hass: HomeAssistant, entry: ConfigEntry) -> Callable[[], None]:
    """Auf neu angelegte Geräte achten; gibt die Abmelde-Funktion zurück."""

    @callback
    def _created(event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        apply_inherited(hass, entry, event.data["device_id"])

    @callback
    def _is_create(event_data: dr.EventDeviceRegistryUpdatedData) -> bool:
        return event_data["action"] == "create"

    return hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, _created, event_filter=_is_create)
