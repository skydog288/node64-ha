"""Diagnose-Download: zeigt die rohen Antworten der Node (ohne Geheimnisse)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_API_KEY

REDACT = {CONF_API_KEY, "token", "password", "secret", "api_key", "key", "privkey"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    coord = entry.runtime_data
    raw = dict(coord.raw)
    metrics = raw.pop("metrics", "")
    return {
        "entry": async_redact_data(dict(entry.data), REDACT),
        "options": dict(entry.options),
        "module_ohne_antwort_404": sorted(coord._missing),
        "fehler": coord.errors,
        "rohdaten": async_redact_data(raw, REDACT),
        "metriken_auszug": (metrics or "")[:4000] if isinstance(metrics, str) else metrics,
    }
