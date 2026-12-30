"""Übergänge von älteren Versionen, ohne dass sich Entitäts-IDs ändern.

1. ``async_migrate_entry``
   * 1.1 -> 1.2: Sensoren der festen Liste, die Version 0.1.0 automatisch
     angelegt *und deaktiviert* hatte, werden eingeschaltet. Was der Benutzer
     selbst deaktiviert hat, bleibt aus.
   * 1.2 -> 1.3: Altlasten ohne Platz in der festen Liste werden entfernt
     (siehe cleanup.py), leere Geräte gleich mit.
   * 1.3 -> 1.4: Healthcheck-IDs werden gehasht, entity_ids bleiben erhalten.
2. ``async_migrate_monitor_hosts``: Monitor64-Hosts wurden bis 0.1.0 über den
   Namen erkannt, jetzt über die ``uid``. Unique-IDs der Entitäten und
   Kennungen der Geräte werden umgeschrieben; die entity_ids bleiben gleich.
   Läuft bei jedem Start, ist aber idempotent.
"""

from __future__ import annotations

import logging
import re

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .cleanup import remove_legacy_entries
from .const import DOMAIN
from .descriptions import HOST_VALUES, default_enabled_uids
from .helpers import as_list, hash_check_id, ident, label, redact_check_secrets

_LOGGER = logging.getLogger(__name__)

CURRENT_MINOR_VERSION = 4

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

    if entry.minor_version < 4:
        async_migrate_check_ids(hass, entry)
        hass.config_entries.async_update_entry(entry, minor_version=4)

    return True


def async_migrate_check_ids(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Auch bei ausgefallenem Check-Endpunkt: alte Token-IDs ohne neue Entitäten migrieren."""
    reg = er.async_get(hass)
    prefix = f"{entry.entry_id}_check_"
    suffixes = {"sensor": "_latency", "binary_sensor": "", "button": "_run"}
    for ent in er.async_entries_for_config_entry(reg, entry.entry_id):
        if ent.platform != DOMAIN or not ent.unique_id.startswith(prefix) or ent.domain not in suffixes:
            continue
        suffix = suffixes[ent.domain]
        rest = ent.unique_id.removeprefix(prefix)
        if not rest.endswith(suffix):
            continue
        raw = rest.removesuffix(suffix) if suffix else rest
        if not raw or re.fullmatch(r"sha256_[0-9a-f]{64}", raw):
            continue
        new_uid = f"{prefix}{hash_check_id(raw)}{suffix}"
        if reg.async_get_entity_id(ent.domain, DOMAIN, new_uid):
            # Bereits migriertes Duplikat gewinnt; keine Klartext-ID zurücklassen.
            reg.async_remove(ent.entity_id)
        else:
            reg.async_update_entity(
                ent.entity_id, new_unique_id=new_uid,
                name=redact_check_secrets(ent.name, {raw}),
                original_name=redact_check_secrets(ent.original_name, {raw}),
            )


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
