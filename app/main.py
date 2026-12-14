"""FastAPI entrypoint, REST API, Prometheus metrics, and background probe loop."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.checker import probe_target
from app.config import Settings, load_settings
from app.db import MonitorStore


class TargetCreate(BaseModel):
    """Payload for creating a new monitored endpoint."""

    name: str = Field(..., min_length=1, max_length=100)
    url: str = Field(..., min_length=4, max_length=500)
    expected_status: int = Field(default=200, ge=100, le=599)


def _escape_prom_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


async def run_all_checks(
    store: MonitorStore,
    client: httpx.AsyncClient,
) -> list[dict[str, Any]]:
    """Probe every configured target concurrently and record results."""
    targets = store.list_targets()
    if not targets:
        return []

    probes = await asyncio.gather(
        *(probe_target(client, t["url"], int(t["expected_status"])) for t in targets)
    )
    return [store.record_check(int(target["id"]), probe) for target, probe in zip(targets, probes)]


async def _scheduler_loop(
    store: MonitorStore,
    client: httpx.AsyncClient,
    interval_seconds: int,
) -> None:
    while True:
        with suppress(Exception):
            await run_all_checks(store, client)
        await asyncio.sleep(interval_seconds)


def create_app(
    settings: Settings | None = None,
    enable_scheduler: bool | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    """Create a configured FastAPI application instance."""
    cfg = settings or load_settings()
    if enable_scheduler is None:
        enable_scheduler = os.environ.get("ENABLE_SCHEDULER", "1") != "0"

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        store = MonitorStore(cfg.database_url)
        store.init_schema()
        store.seed_targets(cfg.seed_targets)

        owns_client = http_client is None
        client = http_client or httpx.AsyncClient(
            timeout=cfg.request_timeout_seconds,
            headers={"User-Agent": "uptime-monitor/1.0"},
        )
        application.state.store = store
        application.state.client = client

        scheduler_task: asyncio.Task[None] | None = None
        if enable_scheduler:
            scheduler_task = asyncio.create_task(
                _scheduler_loop(store, client, cfg.check_interval_seconds)
            )
        try:
            yield
        finally:
            if scheduler_task is not None:
                scheduler_task.cancel()
                with suppress(asyncio.CancelledError):
                    await scheduler_task
            if owns_client:
                await client.aclose()
            store.close()

    app = FastAPI(title="Uptime & Service Monitor", version="1.0.0", lifespan=lifespan)

    @app.get("/health")
    def health(request: Request, response: Response) -> dict[str, str]:
        store: MonitorStore = request.app.state.store
        try:
            ok = store.healthcheck()
        except Exception:
            ok = False
        if not ok:
            response.status_code = 503
            return {"status": "degraded", "database": "error"}
        return {"status": "ok", "database": "ok"}

    @app.get("/api/targets")
    def list_targets(request: Request) -> dict[str, Any]:
        store: MonitorStore = request.app.state.store
        items = store.list_targets_with_summary()
        up_count = sum(1 for item in items if item["latest_check"] and item["latest_check"]["is_up"])
        checked_count = sum(1 for item in items if item["latest_check"] is not None)
        overall = "operational" if checked_count == 0 or up_count == checked_count else "degraded"
        return {
            "overall_status": overall,
            "total_targets": len(items),
            "targets_up": up_count,
            "targets": items,
        }

    @app.post("/api/targets", status_code=201)
    async def create_target(payload: TargetCreate, request: Request) -> dict[str, Any]:
        store: MonitorStore = request.app.state.store
        client: httpx.AsyncClient = request.app.state.client
        try:
            target = store.create_target(
                name=payload.name,
                url=payload.url,
                expected_status=payload.expected_status,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            if "unique" in str(exc).lower():
                raise HTTPException(status_code=409, detail="Target URL already exists") from exc
            raise

        probe = await probe_target(client, target["url"], int(target["expected_status"]))
        latest = store.record_check(int(target["id"]), probe)
        return {**target, "latest_check": latest}

    @app.delete("/api/targets/{target_id}", status_code=204)
    def delete_target(target_id: int, request: Request) -> Response:
        store: MonitorStore = request.app.state.store
        if not store.delete_target(target_id):
            raise HTTPException(status_code=404, detail="Target not found")
        return Response(status_code=204)

    @app.post("/api/targets/{target_id}/check")
    async def trigger_check(target_id: int, request: Request) -> dict[str, Any]:
        store: MonitorStore = request.app.state.store
        client: httpx.AsyncClient = request.app.state.client
        target = store.get_target(target_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Target not found")
        probe = await probe_target(client, target["url"], int(target["expected_status"]))
        return store.record_check(target_id, probe)

    @app.post("/api/checks/run")
    async def run_checks_now(request: Request) -> dict[str, Any]:
        store: MonitorStore = request.app.state.store
        client: httpx.AsyncClient = request.app.state.client
        results = await run_all_checks(store, client)
        return {"checked": len(results), "results": results}

    @app.get("/metrics", response_class=PlainTextResponse)
    def prometheus_metrics(request: Request) -> PlainTextResponse:
        store: MonitorStore = request.app.state.store
        summaries = store.list_targets_with_summary(recent_limit=1)
        total_checks = store.get_total_checks_count()

        lines = [
            "# HELP uptime_target_up Whether the monitored target passed its latest HTTP check (1 = up, 0 = down)",
            "# TYPE uptime_target_up gauge",
            "# HELP uptime_target_latency_ms Response latency of the latest HTTP check in milliseconds",
            "# TYPE uptime_target_latency_ms gauge",
            "# HELP uptime_checks_total Total number of recorded HTTP probes",
            "# TYPE uptime_checks_total counter",
        ]
        for item in summaries:
            latest = item["latest_check"]
            if not latest:
                continue
            labels = f'name="{_escape_prom_label(item["name"])}",url="{_escape_prom_label(item["url"])}"'
            lines.append(f'uptime_target_up{{{labels}}} {1 if latest["is_up"] else 0}')
            lines.append(f'uptime_target_latency_ms{{{labels}}} {latest["latency_ms"]}')
        lines.append(f"uptime_checks_total {total_checks}")
        return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    static_dir = Path(__file__).resolve().parent.parent / "static"
    if static_dir.is_dir():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")

    return app


app = create_app()
