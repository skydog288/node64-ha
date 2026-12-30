"""Konstanten für die Node64-Integration."""

from __future__ import annotations

DOMAIN = "node64"

CONF_API_KEY = "api_key"
CONF_SSL = "ssl"
CONF_VERIFY_SSL = "verify_ssl"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_CAPABILITY_MODE = "capability_mode"
CAPABILITY_LEGACY = "legacy"
CAPABILITY_AUTO = "auto"
CAPABILITY_STRICT = "strict"
CONF_READ_ONLY = "read_only"  # alle schreibenden Aktionen dieser Node sperren
CONF_ADMIN_ONLY_CARDS = "admin_only_cards"
CONF_DIAGNOSTIC_DETAILS = "diagnostic_details"
CONF_ALLOW_WRITE = "allow_write"  # schreibende Aufrufe über node64.api_call
CONF_MONITOR_GUESTS = "monitor_guests"  # VMs und LXCs als Geräte
CONF_MONITOR_CONTAINERS = "monitor_containers"  # Docker-Container als Geräte
CONF_MONITOR_STORAGE = "monitor_storage"  # Speicher, Laufwerke und Backup-Jobs je Host
CONF_INHERIT_AREA = "inherit_area"  # neue Geräte erben Bereich und Labels (areas.py)

DEFAULT_PORT = 8080
DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 15
MAX_SCAN_INTERVAL = 900
DEFAULT_MONITOR_GUESTS = True
DEFAULT_MONITOR_CONTAINERS = False
DEFAULT_MONITOR_STORAGE = True
DEFAULT_INHERIT_AREA = False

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
    # VPN64 (ab Node64 1.7.25); /api/vpn64/cloud fehlt bewusst: es fragt bei jedem Abruf ipv64.net
    "vpn64_status": "/api/vpn64/status",
    "vpn64_clients": "/api/vpn64/clients",
    "vpn64_uplink": "/api/vpn64/uplink",
    "vpn64_routing": "/api/vpn64/routing",  # Netze hinter Geräten, Heimnetz (für die VPN-Karte)
}
METRICS_PATH = "/api/metrics"
# Host mit Diensten (darunter die Gäste); {uid} wird URL-kodiert eingesetzt
MONITOR_HOST_PATH = "/api/monitor64/hosts/{uid}"
# Alle n Zyklen werden alle Hosts auf Gäste und Speicher geprüft, sonst nur bekannte Hosts damit
GUEST_PROBE_EVERY = 30
# Fehler beim Abruf der Details eines Hosts: errors["monitor_host_detail:<uid>"]
DETAIL_ERROR = "monitor_host_detail"
# So viele Abrufe hintereinander darf eine Quelle fehlschlagen, bevor ihr letzter Stand als veraltet gilt
FAILURES_BEFORE_STALE = 3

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
    "vpn64": "VPN64",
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
    "vpn64": "vpn64",
}

SERVICE_API_CALL = "api_call"
SERVICE_DNS64_PAUSE = "dns64_pause"
SERVICE_DNS64_RESUME = "dns64_resume"
