"""Shared request pacing and Retry-After handling for one Node64 connection."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
import math
from time import monotonic

MAX_CONCURRENT = 4
MIN_REQUEST_SPACING = 0.1
DEFAULT_RETRY_AFTER = 30
MAX_LOCAL_BACKOFF = 900
MAX_RETRY_AFTER = 7 * 86400  # reject pathological server-controlled delays


def retry_after_seconds(value: str | None) -> float:
    """Parse HTTP delta-seconds or HTTP-date, with a conservative fallback."""
    if value is not None:
        try:
            seconds = float(value)
        except (ValueError, OverflowError):
            try:
                retry_at = parsedate_to_datetime(value)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                seconds = (retry_at - datetime.now(UTC)).total_seconds()
            except (ValueError, TypeError, OverflowError):
                return DEFAULT_RETRY_AFTER
        if math.isfinite(seconds) and seconds >= 0:
            return min(MAX_RETRY_AFTER, max(1, seconds))
    return DEFAULT_RETRY_AFTER


class RequestLimiter:
    """Limit in-flight requests and pace starts, sharing cooldown across all callers."""

    def __init__(self) -> None:
        self.slots = asyncio.Semaphore(MAX_CONCURRENT)
        self._start_lock = asyncio.Lock()
        self._next_start = 0.0
        self._blocked_until = 0.0
        self._consecutive_limits = 0

    @property
    def remaining(self) -> float:
        return max(0.0, self._blocked_until - monotonic())

    def defer(self, retry_after: float) -> float:
        self._consecutive_limits = min(6, self._consecutive_limits + 1)
        delay = max(retry_after, min(MAX_LOCAL_BACKOFF, DEFAULT_RETRY_AFTER * 2 ** (self._consecutive_limits - 1)))
        self._blocked_until = max(self._blocked_until, monotonic() + delay)
        return self.remaining

    def success(self) -> None:
        if not self.remaining:
            self._consecutive_limits = 0

    async def acquire_start(self) -> float:
        """Return remaining cooldown instead of sleeping through a potentially long Retry-After."""
        async with self._start_lock:
            if self.remaining:
                return self.remaining
            if (wait := self._next_start - monotonic()) > 0:
                await asyncio.sleep(wait)
            if self.remaining:
                return self.remaining
            self._next_start = monotonic() + MIN_REQUEST_SPACING
            return 0.0
