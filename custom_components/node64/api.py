"""Kleiner Client für die lokale Node64-JSON-API."""
from __future__ import annotations

import asyncio
from typing import Any

import aiohttp
from yarl import URL

from .rate_limit import RequestLimiter, retry_after_seconds
from .security import known_read_path, safe_api_path, valid_host


class Node64Error(Exception):
    """Basisfehler."""


class Node64AuthError(Node64Error):
    """API-Key ungültig (401)."""


class Node64ConnectionError(Node64Error):
    """Node nicht erreichbar."""


class Node64TLSError(Node64ConnectionError):
    """TLS certificate or handshake failed; no insecure retry."""


class Node64ReadOnlyError(Node64Error):
    """This connection is configured as read-only."""


class Node64ResponseError(Node64Error):
    """Unerwartetes oder ungültiges Antwortformat der Node."""


class Node64NotFound(Node64Error):
    """404: Endpunkt unbekannt oder Modul ausgeschaltet."""


class Node64ApiError(Node64Error):
    """Sonstiger HTTP-Fehler."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


class Node64RateLimitError(Node64ApiError):
    """HTTP 429 or an active shared cooldown; no request is retried automatically."""

    def __init__(self, retry_after: float) -> None:
        super().__init__(429, "Rate limit aktiv")
        self.retry_after = retry_after


class Node64Api:
    """Spricht mit http(s)://host:port/api/…"""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        api_key: str,
        ssl: bool = False,
        read_only: bool = False,
    ) -> None:
        if not valid_host(host) or not 1 <= port <= 65535:
            raise Node64ConnectionError("Ungültiger Host oder Port")
        self._session = session
        self.read_only = read_only
        self.limiter = RequestLimiter()
        self._base = str(URL.build(scheme="https" if ssl else "http", host=host, port=port))
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "X-Agent-Actor": "homeassistant",
        }

    @property
    def base_url(self) -> str:
        return self._base

    async def request(
        self,
        method: str,
        path: str,
        json: Any = None,
        text: bool = False,
    ) -> Any:
        """Eine Anfrage senden. Gibt JSON (oder Text) zurück."""
        if self.read_only and (method.upper() != "GET" or not known_read_path(path)):
            raise Node64ReadOnlyError("Nur-Lesen-Modus aktiv")
        if not safe_api_path(path):
            raise Node64ResponseError("Ungültiger API-Pfad")
        async with self.limiter.slots:
            if remaining := await self.limiter.acquire_start():
                raise Node64RateLimitError(remaining)
            return await self._request(method, path, json, text)

    async def _request(self, method: str, path: str, json: Any, text: bool) -> Any:
        url = f"{self._base}{path}"
        try:
            async with asyncio.timeout(20):
                async with self._session.request(
                    method, url, headers=self._headers, json=json, allow_redirects=False
                ) as resp:
                    if resp.status == 401:
                        raise Node64AuthError("API-Key ungültig")
                    if resp.status == 404:
                        raise Node64NotFound("Endpunkt nicht gefunden")
                    if resp.status == 429:
                        delay = self.limiter.defer(retry_after_seconds(resp.headers.get("Retry-After")))
                        raise Node64RateLimitError(delay)
                    if resp.status >= 300:
                        # Keine Antworttexte oder URLs mit möglichen Geheimnissen weitergeben.
                        raise Node64ApiError(resp.status, "Unerwarteter HTTP-Status")
                    self.limiter.success()
                    if text:
                        raw = await resp.text()
                        if raw.lstrip().startswith("<"):
                            raise Node64ResponseError("HTML statt Text")
                        return raw
                    if resp.status == 204:
                        return None
                    raw = await resp.text()
                    if not raw.strip():
                        return None
                    try:
                        return await resp.json(content_type=None)
                    except (ValueError, aiohttp.ContentTypeError) as err:
                        raise Node64ResponseError("Ungültiges JSON") from err
        except Node64Error:
            raise
        except aiohttp.ClientSSLError as err:
            raise Node64TLSError(type(err).__name__) from None
        except (aiohttp.ClientError, TimeoutError) as err:
            raise Node64ConnectionError(type(err).__name__) from None

    async def get(self, path: str) -> Any:
        return await self.request("GET", path)

    async def get_text(self, path: str) -> str:
        return await self.request("GET", path, text=True)

    async def post(self, path: str, json: Any = None) -> Any:
        return await self.request("POST", path, json=json)
