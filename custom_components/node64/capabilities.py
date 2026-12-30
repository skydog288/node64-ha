"""Read-only capability discovery from the local Node64 OpenAPI document."""
from __future__ import annotations

import logging
import re
from time import monotonic
from typing import Any

from .api import Node64Api, Node64AuthError, Node64Error, Node64RateLimitError, Node64ResponseError
from .const import CAPABILITY_AUTO, CAPABILITY_LEGACY, CAPABILITY_STRICT

OPENAPI_PATH = "/api/openapi.json"
CACHE_TTL = 6 * 3600
RETRY_INTERVAL = 300
_LOGGER = logging.getLogger(__name__)
_PARAMETER = re.compile(r"\{[^/{}]+\}")


def get_routes(document: Any) -> frozenset[str]:
    """Extract only GET path templates; never resolve refs or server URLs."""
    if not isinstance(document, dict) or not str(document.get("openapi", "")).startswith("3."):
        raise Node64ResponseError("Ungültiges OpenAPI-Dokument")
    paths = document.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise Node64ResponseError("OpenAPI: keine Pfade")
    routes = {
        path for path, spec in paths.items()
        if isinstance(path, str) and path.startswith("/") and not path.startswith("//")
        and isinstance(spec, dict) and isinstance(spec.get("get"), dict)
    }
    # Some specs use /api as a server prefix, others include it in each path.
    if "/status" in routes and "/api/status" not in routes:
        routes = {f"/api{path}" if not path.startswith("/api/") else path for path in routes}
    if "/api/status" not in routes:
        raise Node64ResponseError("OpenAPI: Status-Endpunkt fehlt")
    return frozenset(routes)


def _template(path: str) -> str:
    """Compare path shapes, ignoring the names of template parameters."""
    return _PARAMETER.sub("{}", path)


class CapabilityManager:
    """Per-entry, in-memory cache; failure is not proof of endpoint removal."""

    def __init__(self, mode: str) -> None:
        self.mode = mode if mode in (CAPABILITY_AUTO, CAPABILITY_STRICT) else CAPABILITY_LEGACY
        self._routes: frozenset[str] | None = None
        self._version: str | None = None
        self._due = 0.0
        self._error: str | None = None

    @property
    def state(self) -> str:
        if self.mode == CAPABILITY_LEGACY:
            return "disabled"
        if self._routes is not None:
            return "cached" if self._error else "ready"
        return "fallback" if self.mode == CAPABILITY_AUTO else "unverified"

    @property
    def error(self) -> str | None:
        return self._error

    async def refresh(self, api: Node64Api, version: str | None) -> bool:
        """Refresh after TTL, failed discovery, or firmware change; return True if routes changed."""
        if self.mode == CAPABILITY_LEGACY:
            return False
        previous = self._routes
        if version is not None and version != self._version:
            self._version = version
            self._routes = None
            self._due = 0
        now = monotonic()
        if now < self._due:
            return previous != self._routes
        try:
            self._routes = get_routes(await api.get(OPENAPI_PATH))
        except (Node64AuthError, Node64RateLimitError):
            raise
        except Node64Error as err:
            self._due = now + RETRY_INTERVAL
            if self._error is None:
                _LOGGER.debug("Node64 OpenAPI discovery unavailable (%s)", type(err).__name__)
            self._error = type(err).__name__
        else:
            self._due = now + CACHE_TTL
            self._error = None
        return previous != self._routes

    def supports(self, path: str) -> bool:
        """Only gate known polling routes, not arbitrary services or writes."""
        if path == "/api/status" or self.mode == CAPABILITY_LEGACY:
            return True
        if self._routes is None:
            return self.mode == CAPABILITY_AUTO
        return any(_template(route) == _template(path) for route in self._routes)

    def diagnostics(self) -> dict[str, Any]:
        return {"mode": self.mode, "state": self.state, "get_routes": len(self._routes or ()), "error": self._error}
