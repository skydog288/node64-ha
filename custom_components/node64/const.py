"""Konstanten für die Node64-Integration."""

from __future__ import annotations

DOMAIN = "node64"

CONF_API_KEY = "api_key"
CONF_SSL = "ssl"
CONF_VERIFY_SSL = "verify_ssl"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_ALLOW_WRITE = "allow_write"  # schreibende Aufrufe über node64.api_call

DEFAULT_PORT = 8080
DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 15
MAX_SCAN_INTERVAL = 900

# Name im Coordinator -> Pfad der lokalen Node64-API
ENDPOINTS: dict[str, str] = {
    "status": "/api/status",
    "modules": "/api/modules",
    "version": "/api/version",
    "checks": "/api/checks",
    "monitor_overview": "/api/monitor64/overview",
    "monitor_hosts": "/api/monitor64/hosts",
    "monitor_problems": "/api/monitor64/problems",
    "dns64_status": "/api/dns64/status",
    "dns64_summary": "/api/dns64/summary",
    "dyndns_status": "/api/dyndns/status",
    "certs": "/api/certs",
    "cdn64_hosts": "/api/cdn64/hosts",
    "cdn64_stats": "/api/cdn64/stats",
}
METRICS_PATH = "/api/metrics"

# Endpunkte, die sich langsam ändern oder teuer sind: Name -> (Pfad, Mindestabstand in Sekunden)
SLOW_ENDPOINTS: dict[str, tuple[str, int]] = {
    "honeypot_stats": ("/api/honeypot/stats", 300),
}

# Gruppen = eigene Geräte in Home Assistant
GROUP_NAMES = {
    "node": "",
    "healthchecks": "Healthchecks",
    "monitor64": "Monitor64",
    "dns64": "DNS64",
    "dyndns": "DynDNS64",
    "certs": "Zertifikate",
    "proxy64": "PROXY64",
    "honeypot": "Honeypot64",
    "ipam64": "IPAM64",
    "metrics": "Prometheus-Metriken",
}

# Gruppe -> Name des Node64-Moduls (für die Firmware-Version des Geräts)
GROUP_MODULES = {
    "healthchecks": "healthchecks",
    "monitor64": "monitor64",
    "dns64": "dns64",
    "dyndns": "dyndns",
    "proxy64": "cdn64",
    "honeypot": "honeypot",
    "ipam64": "ipam64",
}

SERVICE_API_CALL = "api_call"
SERVICE_DNS64_PAUSE = "dns64_pause"
SERVICE_DNS64_RESUME = "dns64_resume"
