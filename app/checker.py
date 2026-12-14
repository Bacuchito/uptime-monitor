"""Async HTTP probe logic and URL validation."""

from __future__ import annotations

import time
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx


@dataclass(frozen=True)
class ProbeResult:
    """Outcome of a single HTTP health probe."""

    is_up: bool
    status_code: int | None
    latency_ms: float
    error: str | None


def validate_http_url(url: str) -> str:
    """Validate and normalize an HTTP/HTTPS target URL."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("URL must use http:// or https:// with a valid host")
    return cleaned


async def probe_target(
    client: httpx.AsyncClient,
    url: str,
    expected_status: int = 200,
) -> ProbeResult:
    """Execute one HTTP GET probe and return status, latency, and error details."""
    start = time.perf_counter()
    try:
        response = await client.get(url, follow_redirects=True)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        is_up = response.status_code == expected_status
        error = None if is_up else f"Expected HTTP {expected_status}, got {response.status_code}"
        return ProbeResult(
            is_up=is_up,
            status_code=response.status_code,
            latency_ms=latency_ms,
            error=error,
        )
    except httpx.HTTPError as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return ProbeResult(
            is_up=False,
            status_code=None,
            latency_ms=latency_ms,
            error=type(exc).__name__,
        )
