"""Automated unit and integration tests for Uptime & Service Monitor."""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import MonitorStore
from app.main import create_app


def _make_mock_transport(status_map: dict[str, int]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        code = status_map.get(str(request.url), 200)
        return httpx.Response(status_code=code, text="ok")

    return httpx.MockTransport(handler)


def _build_test_client(tmp_path: Path, status_map: dict[str, int] | None = None) -> TestClient:
    db_file = tmp_path / "test_monitor.db"
    settings = Settings(
        database_url=f"sqlite:///{db_file}",
        check_interval_seconds=60,
        request_timeout_seconds=2.0,
        seed_targets=[
            {"name": "Portfolio", "url": "https://example.com/", "expected_status": 200},
        ],
    )
    mock_client = httpx.AsyncClient(
        transport=_make_mock_transport(status_map or {"https://example.com/": 200})
    )
    app = create_app(settings=settings, enable_scheduler=False, http_client=mock_client)
    return TestClient(app)


def test_health_and_seeded_targets(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "Uptime &amp; Service Monitor" in page.text

        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "database": "ok"}

        res = client.get("/api/targets")
        assert res.status_code == 200
        body = res.json()
        assert body["total_targets"] == 1
        assert body["targets"][0]["name"] == "Portfolio"


def test_target_lifecycle_metrics_and_degraded_state(tmp_path: Path) -> None:
    status_map = {
        "https://example.com/": 200,
        "https://down.example.com/health": 503,
    }
    with _build_test_client(tmp_path, status_map=status_map) as client:
        # Invalid URL rejected
        bad = client.post(
            "/api/targets",
            json={"name": "Bad", "url": "ftp://example.com", "expected_status": 200},
        )
        assert bad.status_code == 400

        # Create degraded target -> probed immediately
        created = client.post(
            "/api/targets",
            json={
                "name": "Payments",
                "url": "https://down.example.com/health",
                "expected_status": 200,
            },
        )
        assert created.status_code == 201
        created_data = created.json()
        assert created_data["latest_check"]["is_up"] is False
        assert created_data["latest_check"]["status_code"] == 503

        # Duplicate URL rejected
        dup = client.post(
            "/api/targets",
            json={
                "name": "Payments Dup",
                "url": "https://down.example.com/health",
                "expected_status": 200,
            },
        )
        assert dup.status_code == 409

        # Run all checks -> overall status reflects degraded target
        run_res = client.post("/api/checks/run")
        assert run_res.status_code == 200
        assert run_res.json()["checked"] == 2

        summary = client.get("/api/targets").json()
        assert summary["overall_status"] == "degraded"
        assert summary["targets_up"] == 1

        # Prometheus metrics endpoint exposes target state & latency
        metrics = client.get("/metrics")
        assert metrics.status_code == 200
        assert 'uptime_target_up{name="Payments",url="https://down.example.com/health"} 0' in metrics.text
        assert 'uptime_target_up{name="Portfolio",url="https://example.com/"} 1' in metrics.text
        assert "uptime_checks_total 3" in metrics.text

        # Delete degraded target -> back to operational
        target_id = created_data["id"]
        deleted = client.delete(f"/api/targets/{target_id}")
        assert deleted.status_code == 204
        assert client.delete(f"/api/targets/{target_id}").status_code == 404


@pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL"),
    reason="TEST_POSTGRES_URL not configured",
)
def test_postgres_store_integration() -> None:
    store = MonitorStore(os.environ["TEST_POSTGRES_URL"])
    store.init_schema()
    assert store.healthcheck() is True
    created = store.create_target("CI Probe", "https://ci.example.com/health", 200)
    assert created["name"] == "CI Probe"
    assert store.delete_target(int(created["id"])) is True
    store.close()
