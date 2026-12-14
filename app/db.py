"""Database persistence layer supporting PostgreSQL (production) and SQLite (local dev/tests)."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from app.checker import ProbeResult, validate_http_url

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - optional when running SQLite-only locally
    psycopg = None
    dict_row = None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class MonitorStore:
    """Unified store for targets and check history over PostgreSQL or SQLite."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.is_postgres = database_url.startswith(("postgres://", "postgresql://"))
        self._lock = threading.Lock()
        self._sqlite_conn: sqlite3.Connection | None = None

        if self.is_postgres and psycopg is None:
            raise RuntimeError("psycopg is required for PostgreSQL DATABASE_URL")

        if not self.is_postgres:
            path = database_url.removeprefix("sqlite:///") or ":memory:"
            self._sqlite_conn = sqlite3.connect(path, check_same_thread=False)
            self._sqlite_conn.row_factory = sqlite3.Row
            self._sqlite_conn.execute("PRAGMA foreign_keys = ON")

    def close(self) -> None:
        if self._sqlite_conn is not None:
            self._sqlite_conn.close()
            self._sqlite_conn = None

    def _ph(self, count: int = 1) -> str:
        token = "%s" if self.is_postgres else "?"
        return ", ".join(token for _ in range(count))

    def _execute(self, sql: str, params: tuple[Any, ...] = (), fetch: str = "none") -> Any:
        if self.is_postgres:
            with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
                with conn.cursor() as cur:
                    cur.execute(sql, params)
                    if fetch == "one":
                        return cur.fetchone()
                    if fetch == "all":
                        return cur.fetchall()
                conn.commit()
            return None

        assert self._sqlite_conn is not None
        with self._lock:
            cur = self._sqlite_conn.execute(sql, params)
            if fetch == "one":
                row = cur.fetchone()
                return dict(row) if row is not None else None
            if fetch == "all":
                return [dict(r) for r in cur.fetchall()]
            self._sqlite_conn.commit()
            return cur.lastrowid

    def init_schema(self) -> None:
        """Create targets and checks tables if they do not exist."""
        id_col = "SERIAL PRIMARY KEY" if self.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
        bool_col = "BOOLEAN NOT NULL" if self.is_postgres else "INTEGER NOT NULL"
        fk_type = "INTEGER NOT NULL REFERENCES targets(id) ON DELETE CASCADE"

        targets_sql = f"""
        CREATE TABLE IF NOT EXISTS targets (
            id {id_col},
            name TEXT NOT NULL,
            url TEXT NOT NULL UNIQUE,
            expected_status INTEGER NOT NULL DEFAULT 200,
            created_at TEXT NOT NULL
        )
        """
        checks_sql = f"""
        CREATE TABLE IF NOT EXISTS checks (
            id {id_col},
            target_id {fk_type},
            is_up {bool_col},
            status_code INTEGER,
            latency_ms REAL NOT NULL,
            error TEXT,
            checked_at TEXT NOT NULL
        )
        """
        index_sql = "CREATE INDEX IF NOT EXISTS idx_checks_target_time ON checks (target_id, checked_at DESC)"

        self._execute(targets_sql)
        self._execute(checks_sql)
        self._execute(index_sql)

    def healthcheck(self) -> bool:
        """Verify database connectivity."""
        row = self._execute("SELECT 1 AS ok", fetch="one")
        return bool(row and row.get("ok") == 1)

    def seed_targets(self, defaults: list[dict[str, Any]]) -> None:
        """Populate default targets only when the targets table is empty."""
        row = self._execute("SELECT COUNT(*) AS cnt FROM targets", fetch="one")
        if row and int(row["cnt"]) > 0:
            return
        for item in defaults:
            self.create_target(
                name=str(item["name"]),
                url=str(item["url"]),
                expected_status=int(item.get("expected_status", 200)),
            )

    def create_target(self, name: str, url: str, expected_status: int = 200) -> dict[str, Any]:
        """Insert a monitored HTTP target and return its stored record."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Target name is required")
        clean_url = validate_http_url(url)
        if not (100 <= expected_status <= 599):
            raise ValueError("expected_status must be between 100 and 599")

        now = _utc_now_iso()
        if self.is_postgres:
            sql = (
                "INSERT INTO targets (name, url, expected_status, created_at) "
                f"VALUES ({self._ph(4)}) RETURNING id, name, url, expected_status, created_at"
            )
            return self._execute(sql, (clean_name, clean_url, expected_status, now), fetch="one")

        sql = (
            "INSERT INTO targets (name, url, expected_status, created_at) "
            f"VALUES ({self._ph(4)})"
        )
        new_id = self._execute(sql, (clean_name, clean_url, expected_status, now))
        return self.get_target(int(new_id))  # type: ignore[return-value]

    def get_target(self, target_id: int) -> dict[str, Any] | None:
        """Return a single target by ID, or None if missing."""
        sql = f"SELECT id, name, url, expected_status, created_at FROM targets WHERE id = {self._ph(1)}"
        return self._execute(sql, (target_id,), fetch="one")

    def list_targets(self) -> list[dict[str, Any]]:
        """Return all configured targets ordered by id."""
        return self._execute(
            "SELECT id, name, url, expected_status, created_at FROM targets ORDER BY id ASC",
            fetch="all",
        )

    def delete_target(self, target_id: int) -> bool:
        """Delete a target and its cascaded checks. Returns True if it existed."""
        existing = self.get_target(target_id)
        if existing is None:
            return False
        self._execute(f"DELETE FROM targets WHERE id = {self._ph(1)}", (target_id,))
        return True

    def record_check(self, target_id: int, probe: ProbeResult) -> dict[str, Any]:
        """Persist a single check result for a target."""
        now = _utc_now_iso()
        is_up_val: Any = probe.is_up if self.is_postgres else int(probe.is_up)
        if self.is_postgres:
            sql = (
                "INSERT INTO checks (target_id, is_up, status_code, latency_ms, error, checked_at) "
                f"VALUES ({self._ph(6)}) RETURNING id, target_id, is_up, status_code, latency_ms, error, checked_at"
            )
            row = self._execute(
                sql,
                (target_id, is_up_val, probe.status_code, probe.latency_ms, probe.error, now),
                fetch="one",
            )
            row["is_up"] = bool(row["is_up"])
            return row

        sql = (
            "INSERT INTO checks (target_id, is_up, status_code, latency_ms, error, checked_at) "
            f"VALUES ({self._ph(6)})"
        )
        check_id = self._execute(
            sql,
            (target_id, is_up_val, probe.status_code, probe.latency_ms, probe.error, now),
        )
        return {
            "id": check_id,
            "target_id": target_id,
            "is_up": probe.is_up,
            "status_code": probe.status_code,
            "latency_ms": probe.latency_ms,
            "error": probe.error,
            "checked_at": now,
        }

    def list_targets_with_summary(self, recent_limit: int = 24) -> list[dict[str, Any]]:
        """Return each target with latest check, 24h uptime percentage, and recent history."""
        targets = self.list_targets()
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        summaries: list[dict[str, Any]] = []

        for target in targets:
            tid = target["id"]
            recent = self._execute(
                "SELECT id, is_up, status_code, latency_ms, error, checked_at "
                f"FROM checks WHERE target_id = {self._ph(1)} ORDER BY id DESC LIMIT {self._ph(1)}",
                (tid, recent_limit),
                fetch="all",
            )
            for c in recent:
                c["is_up"] = bool(c["is_up"])

            window_rows = self._execute(
                f"SELECT is_up, latency_ms FROM checks WHERE target_id = {self._ph(1)} AND checked_at >= {self._ph(1)}",
                (tid, cutoff),
                fetch="all",
            )
            total_24h = len(window_rows)
            up_24h = sum(1 for r in window_rows if bool(r["is_up"]))
            uptime_pct = round((up_24h / total_24h) * 100, 2) if total_24h else None
            avg_latency = (
                round(sum(float(r["latency_ms"]) for r in window_rows) / total_24h, 2)
                if total_24h
                else None
            )

            summaries.append(
                {
                    **target,
                    "latest_check": recent[0] if recent else None,
                    "uptime_24h_pct": uptime_pct,
                    "avg_latency_ms": avg_latency,
                    "checks_24h": total_24h,
                    "recent_checks": list(reversed(recent)),
                }
            )
        return summaries

    def get_total_checks_count(self) -> int:
        """Return total number of recorded probes across all targets."""
        row = self._execute("SELECT COUNT(*) AS cnt FROM checks", fetch="one")
        return int(row["cnt"]) if row else 0
