"""In-memory rate limit for recommendation requests from outside localhost."""

from __future__ import annotations

import time

LOCAL_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
DEFAULT_LIMIT = 20
DEFAULT_WINDOW_SECONDS = 60.0
RATE_LIMIT_MESSAGE = "Too many recommendation requests. Try again shortly."


class RateLimiter:
    def __init__(
        self,
        limit: int = DEFAULT_LIMIT,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
    ) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        recent = [
            stamp
            for stamp in self._hits.get(key, [])
            if current - stamp < self.window_seconds
        ]
        if len(recent) >= self.limit:
            self._hits[key] = recent
            return False
        recent.append(current)
        self._hits[key] = recent
        return True


def is_local_client(host: str | None) -> bool:
    return (host or "") in LOCAL_HOSTS


def client_ip(
    request_host: str | None,
    forwarded_for: str | None = None,
    real_ip: str | None = None,
) -> str:
    """Prefer the original browser address when a proxy sits in front of the API."""
    if forwarded_for:
        first = forwarded_for.split(",", 1)[0].strip()
        if first:
            return first
    if real_ip and real_ip.strip():
        return real_ip.strip()
    return request_host or ""
