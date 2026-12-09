"""Diagnose-Download: zeigt die rohen Antworten der Node (ohne Geheimnisse)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_API_KEY
from .coordinator import Node64ConfigEntry

# Nutzer hängen die Diagnose öffentlich an Issues: Geheimnisse, Adressen und eigene Domains schwärzen
REDACT = {
    CONF_API_KEY,
    CONF_HOST,
    "token",
    "password",
    "secret",
    "privkey",
    "pending_code",
    "account_id",
    "ip",
    "address",
    "hostname",
    "target",
    "names",
}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: Node64ConfigEntry) -> dict[str, Any]:
    coord = entry.runtime_data
    raw = dict(coord.raw)
    metrics = raw.pop("metrics", "")
    return {
        "entry": async_redact_data(dict(entry.data), REDACT),
        "options": dict(entry.options),
        "module_ohne_antwort_404": coord.missing,
        "fehler": coord.errors,
        "rohdaten": async_redact_data(raw, REDACT),
        "metriken_auszug": (metrics or "")[:4000] if isinstance(metrics, str) else metrics,
    }
