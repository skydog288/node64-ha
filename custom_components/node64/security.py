"""Security policy shared by all Node64 action and dashboard handlers."""
from __future__ import annotations

import ipaddress
import re
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

from homeassistant.exceptions import ServiceValidationError

from .const import CONF_ADMIN_ONLY_CARDS, CONF_READ_ONLY, DOMAIN, ENDPOINTS, METRICS_PATH, SLOW_ENDPOINTS

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection

    from .coordinator import Node64Coordinator


def valid_host(host: str) -> bool:
    """Accept an IP literal or hostname, not a URL, credentials or control characters."""
    if not host or any(c.isspace() or ord(c) < 32 for c in host) or "%" in host:
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        try:
            hostname = host.rstrip(".").encode("idna").decode("ascii")
        except UnicodeError:
            return False
        return len(hostname) <= 253 and all(
            re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
            for label in hostname.split(".")
        )
    return True


# Arbitrary GET can have side effects (e.g. /api/push/{token}); only known reads in read-only mode.
_READ_PATHS = set(ENDPOINTS.values()) | {METRICS_PATH, "/api/openapi.json", "/api/honeypot/events",
                                         "/api/honeypot/status"} | {p for p, _ in SLOW_ENDPOINTS.values()}


def safe_api_path(path: str) -> bool:
    """Reject URL injection, traversal and encoded traversal before the bearer token is sent."""
    if any(ord(c) < 32 or ord(c) == 127 for c in path):
        return False
    try:
        parts = urlsplit(path)
    except ValueError:
        return False
    decoded = unquote(parts.path)
    return (not parts.scheme and not parts.netloc and not parts.fragment and decoded.startswith("/api/")
            and "%" not in decoded and "\\" not in decoded and ".." not in decoded.split("/")
            and not any(ord(c) < 32 or ord(c) == 127 for c in decoded))


def known_read_path(path: str) -> bool:
    if not safe_api_path(path):
        return False
    route = unquote(urlsplit(path).path)
    return route in _READ_PATHS or bool(re.fullmatch(r"/api/monitor64/hosts/[^/]+", route))


def ensure_write_allowed(coordinator: Node64Coordinator) -> None:
    """Global write lock for this config entry, independent of api_call permissions."""
    if coordinator.entry.options.get(CONF_READ_ONLY, False):
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="read_only")


def card_allowed(coordinator: Node64Coordinator, connection: ActiveConnection, msg_id: int) -> bool:
    """Optionally restrict both custom dashboard WebSockets to HA admins."""
    if coordinator.entry.options.get(CONF_ADMIN_ONLY_CARDS, False) and not connection.user.is_admin:
        connection.send_error(msg_id, "unauthorized", "Node64 dashboard access restricted to administrators")
        return False
    return True
