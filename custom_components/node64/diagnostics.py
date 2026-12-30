"""Diagnose-Download: zeigt die rohen Antworten der Node (ohne Geheimnisse)."""
from __future__ import annotations

import re
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_API_KEY
from .coordinator import Node64ConfigEntry
from .helpers import as_list, check_secrets, redact_check_secrets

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
    "router",
    "target",
    "names",
    # VPN64: Schlüssel, Gegenstellen und Netze
    "public_key",
    "peer_public_key",
    "endpoint",
    "current_endpoint",
    "address4",
    "address6",
    "addresses",
    "net4",
    "net6",
    "home_nets",
    "dns",
    "allowed_ips",
    "announced",
    "missing",
    "network",
    "peer",
    "gateway",
    "via_detail",  # Routing-Tabelle: VPN-Adresse des Geräts
    "networks",  # Netze hinter VPN-Geräten (Attribut)
}

# Label-Werte der Metriken können Zertifikats- und Hostnamen enthalten: alle schwärzen außer diesen
SAFE_LABELS = {"le", "quantile", "result"}
METRICS_EXCERPT = 4000
_LABEL = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)="((?:[^"\\]|\\.)*)"')


def redact_metrics(text: str) -> str:
    """Metriknamen und Zahlen behalten, Label-Werte schwärzen; HELP-Texte bleiben unverändert."""

    def _label(m: re.Match[str]) -> str:
        return m.group(0) if m.group(1) in SAFE_LABELS else f'{m.group(1)}="{REDACTED}"'

    lines = []
    for line in text.splitlines():
        if not line.startswith("#") and "{" in line:
            head, _, rest = line.partition("{")
            labels, _, tail = rest.rpartition("}")
            # Nicht sauber lesbar: ganzen Label-Block schwärzen
            unreadable = _LABEL.sub("", labels).replace(",", "").strip()
            labels = REDACTED if unreadable else _LABEL.sub(_label, labels)
            line = f"{head}{{{labels}}}{tail}"
        lines.append(line)
    out = "\n".join(lines)
    # Erst schwärzen, dann kürzen – und nur ganze Zeilen behalten
    if len(out) > METRICS_EXCERPT:
        out = out[:METRICS_EXCERPT].rpartition("\n")[0]
    return out


def redact_errors(errors: dict[str, str]) -> dict[str, str]:
    """Nur den Fehlertyp ausgeben: Fehlermeldungen können Host-Adressen oder Antworttexte enthalten."""
    return {name: str(msg).partition(":")[0].strip() or "Fehler" for name, msg in errors.items()}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: Node64ConfigEntry) -> dict[str, Any]:
    coord = entry.runtime_data
    raw = dict(coord.raw)
    metrics = raw.pop("metrics", "")
    secrets = set().union(*(check_secrets(item) for item in as_list(raw.get("checks"), "checks")))
    return redact_check_secrets({
        "entry": async_redact_data(dict(entry.data), REDACT),
        "options": dict(entry.options),
        "module_ohne_antwort_404": coord.missing,
        "capabilities": coord.capabilities.diagnostics(),
        "poll_interval_seconds": coord.update_interval.total_seconds(),
        "unsupported_poll_sources": (coord.data or {}).get("_unsupported", []),
        "fehler": redact_errors(coord.errors),
        "rohdaten": async_redact_data(raw, REDACT),
        "metriken_auszug": redact_metrics(metrics) if isinstance(metrics, str) else None,
    }, secrets)
