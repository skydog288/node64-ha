"""Übergänge von älteren Versionen, ohne dass sich Entitäts-IDs ändern.

1. ``async_migrate_entry``
   * 1.1 -> 1.2: Sensoren der festen Liste, die Version 0.1.0 automatisch
     angelegt *und deaktiviert* hatte, werden eingeschaltet. Was der Benutzer
     selbst deaktiviert hat, bleibt aus.
   * 1.2 -> 1.3: Altlasten ohne Platz in der festen Liste werden entfernt
     (siehe cleanup.py), leere Geräte gleich mit.
2. ``async_migrate_monitor_hosts``: Monitor64-Hosts wurden bis 0.1.0 über den
   Namen erkannt, jetzt über die ``uid``. Unique-IDs der Entitäten und
   Kennungen der Geräte werden umgeschrieben; die entity_ids bleiben gleich.
   Läuft bei jedem Start, ist aber idempotent.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .cleanup import remove_legacy_entries
from .const import DOMAIN
from .descriptions import HOST_VALUES, default_enabled_uids
from .helpers import as_list, ident, label

_LOGGER = logging.getLogger(__name__)

CURRENT_MINOR_VERSION = 3

# Endungen der Host-Entitäten (Sensoren, Binärsensor)
HOST_SUFFIXES = {"state", "problem", "disk", *HOST_VALUES}


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if entry.version > 1:
        return False  # Downgrade nicht möglich

    if entry.minor_version < 2:
        reg = er.async_get(hass)
        prefix = f"{entry.entry_id}_"
        wanted = default_enabled_uids()
        enabled = 0
        for ent in er.async_entries_for_config_entry(reg, entry.entry_id):
            uid = ent.unique_id.removeprefix(prefix)
            if ent.disabled_by is er.RegistryEntryDisabler.INTEGRATION and uid in wanted:
                reg.async_update_entity(ent.entity_id, disabled_by=None)
                enabled += 1
        _LOGGER.info("Node64: %s Sensoren der festen Liste eingeschaltet", enabled)
        hass.config_entries.async_update_entry(entry, minor_version=2)

    if entry.minor_version < 3:
        entities, devices = remove_legacy_entries(hass, entry)
        _LOGGER.info("Node64: %s alte Entitäten und %s leere Geräte entfernt", entities, devices)
        hass.config_entries.async_update_entry(entry, minor_version=3)

    return True


def async_migrate_monitor_hosts(hass: HomeAssistant, entry: ConfigEntry, hosts_data: object) -> None:
    """Host-Kennungen von Name auf uid umstellen (erster Host gleichen Namens gewinnt, wie in 0.1.0)."""
    name_to_uid: dict[str, str] = {}
    for host in as_list(hosts_data, "hosts"):
        uid, name = ident(host), label(host)
        if uid and name != "?" and name not in name_to_uid:
            name_to_uid[name] = uid
    # Längste Namen zuerst: "NAS_Docker" darf nicht als "NAS" + "Docker_cpu" gelesen werden
    names = sorted((n for n, u in name_to_uid.items() if n != u), key=len, reverse=True)
    if not names:
        return

    eid = entry.entry_id
    ent_reg = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(ent_reg, eid):
        rest = ent.unique_id.removeprefix(f"{eid}_host_")
        if rest == ent.unique_id:
            continue
        for name in names:
            suffix = rest.removeprefix(f"{name}_")
            if suffix != rest and suffix in HOST_SUFFIXES:
                new_uid = f"{eid}_host_{name_to_uid[name]}_{suffix}"
                if ent_reg.async_get_entity_id(ent.domain, DOMAIN, new_uid):
                    _LOGGER.warning("Node64: %s nicht migriert, %s existiert schon", ent.entity_id, new_uid)
                else:
                    ent_reg.async_update_entity(ent.entity_id, new_unique_id=new_uid)
                break

    dev_reg = dr.async_get(hass)
    for name in names:
        old = dev_reg.async_get_device_by_identifier((DOMAIN, f"{eid}_monitor64_{name}"), eid)
        new_ident = (DOMAIN, f"{eid}_monitor64_{name_to_uid[name]}")
        if old is None or dev_reg.async_get_device_by_identifier(new_ident, eid):
            continue
        dev_reg.async_update_device(old.id, new_identifiers={new_ident})
