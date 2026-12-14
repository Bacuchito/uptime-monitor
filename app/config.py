"""Application configuration loaded from environment variables."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass


DEFAULT_TARGETS = [
    {"name": "Portfolio Site", "url": "https://bacuchito.github.io/", "expected_status": 200},
    {"name": "B2 Beruf Workbench", "url": "https://bacuchito.github.io/B2/", "expected_status": 200},
    {"name": "Olena Diakonova Web", "url": "https://bacuchito.github.io/Olena-Web/", "expected_status": 200},
]


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the uptime monitor."""

    database_url: str
    check_interval_seconds: int
    request_timeout_seconds: float
    seed_targets: list[dict]


def load_settings() -> Settings:
    """Build Settings from environment variables with safe local defaults."""
    raw_targets = os.environ.get("MONITOR_TARGETS", "").strip()
    if raw_targets:
        parsed = json.loads(raw_targets)
        if not isinstance(parsed, list):
            raise ValueError("MONITOR_TARGETS must be a JSON array")
        seed_targets = parsed
    else:
        seed_targets = list(DEFAULT_TARGETS)

    return Settings(
        database_url=os.environ.get("DATABASE_URL", "sqlite:///./uptime_monitor.db"),
        check_interval_seconds=max(5, int(os.environ.get("CHECK_INTERVAL_SECONDS", "60"))),
        request_timeout_seconds=max(1.0, float(os.environ.get("REQUEST_TIMEOUT_SECONDS", "5.0"))),
        seed_targets=seed_targets,
    )
