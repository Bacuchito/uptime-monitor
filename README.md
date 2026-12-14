# Uptime & Service Monitor

![Python](https://img.shields.io/badge/Python-3.11-3776ab?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-REST%20%2B%20Async-009688?style=flat-square&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169e1?style=flat-square&logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ed?style=flat-square&logo=docker&logoColor=white)

**EN:** A self-hosted HTTP uptime & latency monitoring service built with **FastAPI**, **PostgreSQL 16**, **Nginx**, and **Docker Compose** — featuring an async background probe loop, a responsive status dashboard, Prometheus `/metrics` exposition, and automated CI tests against PostgreSQL.

<details>
<summary>🇩🇪 <strong>Deutsche Zusammenfassung</strong></summary>

Ein selbst gehosteter HTTP-Uptime- und Latenz-Monitor auf Basis von **FastAPI**, **PostgreSQL 16**, **Nginx** und **Docker Compose** – mit asynchronem Hintergrund-Scheduler, responsivem Status-Dashboard, Prometheus-kompatiblem `/metrics`-Endpunkt sowie automatisierten Unit- und PostgreSQL-Integrationstests in GitHub Actions.

</details>

---

## Architecture

```text
  Browser / Prometheus
           │
           ▼ (:80)
  ┌─────────────────┐     proxy_pass      ┌──────────────────────────┐
  │      Nginx      │ ──────────────────► │  FastAPI + Probe Worker  │
  └─────────────────┘                     │        (:8000)           │
                                          └────────────┬─────────────┘
                                                       │ SQL (psycopg)
                                                       ▼
                                          ┌──────────────────────────┐
                                          │     PostgreSQL 16        │
                                          └──────────────────────────┘
```

---

## Key Features

- **Async Probe Scheduler:** Periodically checks configured HTTP/HTTPS endpoints concurrently via `httpx`, recording status code, latency (`ms`), and failure diagnostics.
- **Status Dashboard (`/`):** Responsive light/dark status board showing overall operational state, 24h uptime percentage, average latency, 24-bar probe timeline, and an accessible modal to add/remove targets.
- **Prometheus Metrics (`/metrics`):** Exposes `uptime_target_up`, `uptime_target_latency_ms`, and `uptime_checks_total` in Prometheus text exposition format.
- **Dual Storage Adapter:** Runs on **PostgreSQL 16** in production/Docker Compose and **SQLite** for zero-setup local development.
- **CI/CD Verified:** Automated Ruff linting, deterministic HTTP mock tests, real PostgreSQL 16 integration tests, `docker compose config`, and non-root Docker image builds via GitHub Actions.

---

## API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Service and database readiness check |
| `GET` | `/api/targets` | List targets with latest probe, 24h uptime %, and recent timeline |
| `POST` | `/api/targets` | Register a new endpoint and run an immediate probe |
| `DELETE` | `/api/targets/{id}` | Remove a monitored target |
| `POST` | `/api/targets/{id}/check` | Trigger an on-demand probe for one target |
| `POST` | `/api/checks/run` | Trigger probes for all targets |
| `GET` | `/metrics` | Prometheus text metrics |

---

## Quick Start (Docker Compose)

1. Copy `.env.example` to `.env` and set a strong `POSTGRES_PASSWORD`:

```bash
cp .env.example .env
```

2. Build and start PostgreSQL, FastAPI monitor, and Nginx:

```bash
docker compose up --build
```

3. Open [http://localhost](http://localhost) for the dashboard or [http://localhost/metrics](http://localhost/metrics) for Prometheus telemetry.

---

## Local Development & Tests (Without Docker)

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
ruff check .
pytest -v
uvicorn app.main:app --reload
```
