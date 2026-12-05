"""Feste Liste der Node64-Sensoren.

Jeder Eintrag beschreibt genau einen Wert aus der Node64-API oder aus
``/api/metrics``. Die ``uid`` ist Teil der Unique-ID in Home Assistant und darf
sich nicht ändern, sonst entstehen neue Entitäten (und Dashboards zeigen ins Leere).
Die uids entsprechen bewusst dem Schema der automatisch erzeugten Sensoren aus
Version 0.1.0 (``<endpunkt>:<pfad>`` bzw. ``metric:<name>|``).
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfInformation, UnitOfTime
from homeassistant.helpers.entity import EntityCategory

DIAG = EntityCategory.DIAGNOSTIC
MEAS = SensorStateClass.MEASUREMENT
TOTAL = SensorStateClass.TOTAL_INCREASING


def translation_key(uid: str) -> str:
    """Übersetzungsschlüssel aus der (unveränderlichen) uid, z. B. "dns64_summary:summary.total"."""
    return re.sub(r"[^a-z0-9]+", "_", uid.lower()).strip("_")


@dataclass(frozen=True, kw_only=True)
class SensorDesc:
    """Ein Sensor aus einem JSON-Endpunkt (``source`` + ``path``) oder einer Metrik (``metric``).

    Der Anzeigename steht in den Übersetzungen unter ``entity.sensor.<key>``.
    """

    group: str
    source: str | None = None  # Coordinator-Schlüssel, z. B. "dns64_summary"
    path: str | None = None  # Punkt-Pfad im JSON, z. B. "summary.total"
    metric: str | None = None  # Prometheus-Name ohne Labels
    timestamp: bool = False  # Wert ist ein Zeitpunkt (ISO-Text oder Unix-Zeit)
    unit: str | None = None
    device_class: SensorDeviceClass | None = None
    state_class: SensorStateClass | None = None
    suggested_unit: str | None = None
    precision: int | None = None
    category: EntityCategory | None = None
    enabled: bool = True
    icon: str | None = None

    @property
    def uid(self) -> str:
        if self.metric:
            return f"metric:{self.metric}|"
        return f"{self.source}:{self.path}"

    @property
    def key(self) -> str:
        return translation_key(self.uid)


@dataclass(frozen=True, kw_only=True)
class BinaryDesc:
    """Ein Ja/Nein-Wert aus einem JSON-Endpunkt (Name unter ``entity.binary_sensor.<key>``)."""

    group: str
    source: str
    path: str
    device_class: BinarySensorDeviceClass | None = None
    category: EntityCategory | None = None
    enabled: bool = True
    icon: str | None = None

    @property
    def uid(self) -> str:
        return f"{self.source}:{self.path}"

    @property
    def key(self) -> str:
        return translation_key(self.uid)


def _bytes(group: str, metric: str, suggested: str, **kw) -> SensorDesc:
    return SensorDesc(
        group=group,
        metric=metric,
        unit=UnitOfInformation.BYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=MEAS,
        suggested_unit=suggested,
        precision=1,
        **kw,
    )


def _ts(group: str, **kw) -> SensorDesc:
    return SensorDesc(group=group, timestamp=True, device_class=SensorDeviceClass.TIMESTAMP, **kw)


def _count(group: str, **kw) -> SensorDesc:
    kw.setdefault("state_class", MEAS)
    return SensorDesc(group=group, **kw)


def _total(group: str, metric: str, **kw) -> SensorDesc:
    return SensorDesc(group=group, metric=metric, state_class=TOTAL, **kw)


SENSORS: tuple[SensorDesc, ...] = (
    # --- Node -----------------------------------------------------------
    SensorDesc(
        group="node", metric="node64_uptime_seconds",
        unit=UnitOfTime.SECONDS, device_class=SensorDeviceClass.DURATION, state_class=MEAS,
        suggested_unit=UnitOfTime.DAYS, precision=1, category=DIAG,
    ),
    _ts("node", metric="node64_start_time_seconds", category=DIAG),
    _count("node", metric="node64_cpu_cores", category=DIAG, icon="mdi:cpu-64-bit"),
    _bytes("node", "node64_data_disk_free_bytes", UnitOfInformation.GIGABYTES),
    _bytes("node", "node64_data_disk_size_bytes", UnitOfInformation.GIGABYTES, category=DIAG),
    _bytes("node", "node64_database_bytes", UnitOfInformation.MEGABYTES, category=DIAG),
    _count("node", metric="node64_link_connected", category=DIAG, icon="mdi:cloud-check"),
    _count("node", metric="node64_link_linked", category=DIAG, icon="mdi:link"),
    _ts("node", metric="node64_link_last_sync_seconds", category=DIAG),
    _count("node", metric="node64_link_online_checks_today", icon="mdi:counter"),
    _count("node", metric="node64_link_online_checks_limit", category=DIAG),
    _count("node", metric="node64_link_outbox", category=DIAG),
    _count("node", metric="node64_link_conflicts", category=DIAG),
    _count("node", metric="node64_group_members", category=DIAG, enabled=False),
    _count("node", metric="node64_group_members_online", category=DIAG, enabled=False),
    _count("node", metric="node64_group_members_suspended", category=DIAG, enabled=False
    ),
    _count("node", metric="node64_mcp_enabled", category=DIAG, enabled=False),
    # --- Healthchecks ---------------------------------------------------
    _count("healthchecks", metric="node64_hc_incidents_open", icon="mdi:alert-octagon"),
    # --- Monitor64 ------------------------------------------------------
    _count("monitor64", source="monitor_overview", path="services", icon="mdi:format-list-checks"),
    _count("monitor64", source="monitor_overview", path="unreachable", icon="mdi:lan-disconnect"),
    _count("monitor64", source="monitor_overview", path="open_unacked", icon="mdi:bell-alert"),
    _count("monitor64", source="monitor_overview", path="counts.ok", icon="mdi:check-circle"),
    _count("monitor64", source="monitor_overview", path="counts.warn", icon="mdi:alert"),
    _count("monitor64", source="monitor_overview", path="counts.crit", icon="mdi:alert-circle"),
    _count("monitor64", source="monitor_overview", path="counts.unknown", icon="mdi:help-circle"),
    # --- DNS64 ----------------------------------------------------------
    _count("dns64", source="dns64_status", path="router", state_class=None, icon="mdi:router"),
    SensorDesc(group="dns64", source="dns64_status", path="listen", category=DIAG),
    SensorDesc(group="dns64", source="dns64_status", path="version", category=DIAG, icon="mdi:tag"),
    SensorDesc(
        group="dns64", source="dns64_status", path="retentionDays",
        unit=UnitOfTime.DAYS, category=DIAG,
    ),
    SensorDesc(group="dns64", source="dns64_status", path="routerSource", category=DIAG,
               enabled=False),
    _ts("dns64", source="dns64_status", path="startedAt", category=DIAG),
    _count("dns64", source="dns64_summary", path="blocklistSize", icon="mdi:shield-off"),
    _ts("dns64", source="dns64_summary", path="listsLoadedAt", category=DIAG),
    _count("dns64", source="dns64_summary", path="summary.total", icon="mdi:dns"),
    _count("dns64", source="dns64_summary", path="summary.blocked", icon="mdi:shield-check"),
    _count("dns64", source="dns64_summary", path="summary.cached", icon="mdi:cached"),
    _count("dns64", source="dns64_summary", path="summary.clients", icon="mdi:devices"),
    SensorDesc(
        group="dns64", source="dns64_summary", path="summary.avgUpstreamMs",
        unit=UnitOfTime.MILLISECONDS, device_class=SensorDeviceClass.DURATION, state_class=MEAS, precision=1,
    ),
    SensorDesc(
        group="dns64", source="dns64_summary", path="uptimeSeconds",
        unit=UnitOfTime.SECONDS, device_class=SensorDeviceClass.DURATION, state_class=MEAS,
        suggested_unit=UnitOfTime.DAYS, precision=1, category=DIAG, enabled=False,
    ),
    _count("dns64", metric="node64_dns64_up", category=DIAG),
    _count("dns64", metric="node64_dns64_blocking_paused", category=DIAG, enabled=False),
    _count("dns64", metric="node64_dns64_cache_entries", category=DIAG),
    _count("dns64", metric="node64_dns64_cache_max_entries", category=DIAG),
    _total("dns64", "node64_dns64_cache_hits_total", category=DIAG),
    _total("dns64", "node64_dns64_cache_misses_total", category=DIAG),
    _total("dns64", "node64_dns64_cache_stale_served_total", category=DIAG, enabled=False),
    _total("dns64", "node64_dns64_querylog_dropped_total", category=DIAG),
    _total("dns64", "node64_dns64_refused_total", icon="mdi:cancel"),
    _total("dns64", "node64_dns64_query_duration_seconds_count", category=DIAG, enabled=False),
    SensorDesc(
        group="dns64", metric="node64_dns64_query_duration_seconds_sum",
        unit=UnitOfTime.SECONDS, device_class=SensorDeviceClass.DURATION, state_class=TOTAL,
        category=DIAG, enabled=False,
    ),
    _ts("dns64", metric="node64_dns64_start_time_seconds", category=DIAG, enabled=False),
    # --- DynDNS64 -------------------------------------------------------
    SensorDesc(
        group="dyndns", source="dyndns_status", path="interval_minutes",
        unit=UnitOfTime.MINUTES, category=DIAG,
    ),
    SensorDesc(group="dyndns", source="dyndns_status", path="ipv4.ip", icon="mdi:ip"),
    SensorDesc(group="dyndns", source="dyndns_status", path="ipv6.ip", icon="mdi:ip"),
    _ts("dyndns", source="dyndns_status", path="ipv4.changed_at"),
    _ts("dyndns", source="dyndns_status", path="ipv6.changed_at", enabled=False),
    SensorDesc(group="dyndns", source="dyndns_status", path="ipv6.error", category=DIAG,
               enabled=False),
    _count("dyndns", source="dyndns_status", path="limit.used", icon="mdi:update"),
    _count("dyndns", source="dyndns_status", path="limit.limit", category=DIAG),
    _count("dyndns", metric="node64_dyndns_updates_24h", category=DIAG, enabled=False),
    # --- Zertifikate ----------------------------------------------------
    _count("certs", metric="node64_certs", icon="mdi:certificate"),
    # --- PROXY64 --------------------------------------------------------
    _count("proxy64", source="cdn64_stats", path="dropped", category=DIAG),
    _count("proxy64", metric="node64_cdn64_hosts", category=DIAG, enabled=False),
    _count("proxy64", metric="node64_cdn64_honeypot_blocks", icon="mdi:shield-lock"),
    _total("proxy64", "node64_cdn64_honeypot_blocks_total"),
    _total("proxy64", "node64_cdn64_honeypot_decoy_total"),
    _total("proxy64", "node64_cdn64_honeypot_rejected_total"),
    _total("proxy64", "node64_cdn64_honeypot_reported_total", category=DIAG),
    _count("proxy64", metric="node64_cdn64_online_domains_used", category=DIAG),
    _count("proxy64", metric="node64_cdn64_online_domains_limit", category=DIAG),
    _count("proxy64", metric="node64_cdn64_online_subdomains_used", category=DIAG),
    _count("proxy64", metric="node64_cdn64_online_subdomains_limit", category=DIAG),
    _bytes("proxy64", "node64_cdn64_online_traffic_used_bytes", UnitOfInformation.GIGABYTES),
    _bytes("proxy64", "node64_cdn64_online_traffic_limit_bytes",
           UnitOfInformation.GIGABYTES, category=DIAG),
    _ts("proxy64", metric="node64_cdn64_online_last_sync_seconds", category=DIAG),
    _count("proxy64", metric="node64_cdn64_online_sync_ok", category=DIAG),
    # --- Honeypot64 -----------------------------------------------------
    _count("honeypot", metric="node64_honeypot_up", category=DIAG),
    _count("honeypot", metric="node64_honeypot_unique_sources", icon="mdi:incognito"),
    _count("honeypot", metric="node64_honeypot_services", category=DIAG),
    _count("honeypot", metric="node64_honeypot_services_listening", category=DIAG),
    _count("honeypot", metric="node64_honeypot_buffer_events", category=DIAG),
    _total("honeypot", "node64_honeypot_dropped_total", category=DIAG),
    _total("honeypot", "node64_honeypot_log_lines_total", category=DIAG, enabled=False),
    _total("honeypot", "node64_honeypot_proxy_access_total"),
    _total("honeypot", "node64_honeypot_proxy_access_dropped_total", category=DIAG),
    _total("honeypot", "node64_honeypot_proxy_blocks_total"),
    _total("honeypot", "node64_honeypot_proxy_decoy_total"),
    _total("honeypot", "node64_honeypot_report_sources_total"),
    _total("honeypot", "node64_honeypot_report_errors_total", category=DIAG),
    _ts("honeypot", metric="node64_honeypot_report_last_success_timestamp"),
    # --- IPAM64 ---------------------------------------------------------
    _count("ipam64", metric="node64_ipam64_prefixes", icon="mdi:ip-network"),
    _count("ipam64", metric="node64_ipam64_conflicts", icon="mdi:alert"),
    _count("ipam64", metric="node64_ipam64_hints", icon="mdi:information"),
    _count("ipam64", metric="node64_ipam64_unknown_devices", icon="mdi:help-network"),
    _ts("ipam64", metric="node64_ipam64_last_scan_seconds", category=DIAG),
)

BINARY_SENSORS: tuple[BinaryDesc, ...] = (
    BinaryDesc(
        group="monitor64", source="monitor_overview", path="running",
        device_class=BinarySensorDeviceClass.RUNNING,
    ),
    BinaryDesc(group="dns64", source="dns64_status", path="blocking.paused",
               icon="mdi:pause-circle"),
    BinaryDesc(group="dns64", source="dns64_status",
               path="blocking.until_resumed", enabled=False),
    BinaryDesc(group="dyndns", source="dyndns_status", path="ipv4.no_route",
               device_class=BinarySensorDeviceClass.PROBLEM, category=DIAG),
    BinaryDesc(group="dyndns", source="dyndns_status", path="ipv6.no_route",
               device_class=BinarySensorDeviceClass.PROBLEM, category=DIAG),
    BinaryDesc(group="proxy64", source="cdn64_stats", path="decoy_active", icon="mdi:fishbowl"),
)

# Monitor64-Hosts: Pfad im Host-Objekt -> (Einheit, aktiv); Name unter entity.sensor.host_<pfad>
HOST_VALUES: dict[str, tuple[str | None, bool]] = {
    "cpu": (PERCENTAGE, True),
    "ram": (PERCENTAGE, True),
    "services": (None, True),
    "problems": (None, True),
    "new": (None, False),
    "vanished": (None, False),
}

def default_enabled_uids() -> set[str]:
    """uids, die standardmäßig aktiv sind (für die Migration früher deaktivierter Einträge)."""
    return {d.uid for d in (*SENSORS, *BINARY_SENSORS) if d.enabled}
