# Kitchen Vision — Offline MVP Skeleton

This repository implements the offline MVP skeleton described in `docs/Kitchen_Vision_Plan.md`. It uses synthetic video observations and mock model adapters, so it is a framework and contract demo, not a trained production system.

## What works now

- Deterministic replay of a synthetic 30-second camera session.
- PPE temporal state machine with visibility gates, grace periods, cooldowns, and `unclear` handling.
- Line-crossing and zone counting with stable-side checks and idempotency keys.
- FastAPI service with authentication, cameras, events, review, counts, CSV exports, evidence stub, health endpoints, and report schedules.
- SQLite persistence for local development; PostgreSQL via Docker Compose.
- React dashboard skeleton with overview, events, counts, cameras, and reports screens.
- Unit and integration tests, lint, and type checking configuration.

## What is intentionally deferred

- Real RTSP ingest and reconnect loops.
- Real detector/tracker weights and GPU inference scheduler.
- Snapshot storage and signed evidence delivery.
- Email/WhatsApp delivery and durable scheduling.
- PDF exports and full RBAC/OIDC integration.

## Quick start

No Docker or `.env` file is needed. Use three terminals.

Terminal 1 — API:

```powershell
py -m pip install -r requirements.txt -r requirements-dev.txt
py -m uvicorn api.app:app --reload --port 8000
```

Open `http://localhost:8000/docs` for API documentation. The default development API key is `dev-key`.

Terminal 2 — synthetic replay:

```powershell
py -m worker.main --duration 30 --fps 5 --output data/events.jsonl
```

The worker publishes to `http://localhost:8000` and appends the same events to `data/events.jsonl`. Use `--no-api` for JSONL-only output.

Terminal 3 — dashboard:

```powershell
cd dashboard
npm install
npm run dev
```

Open `http://localhost:5173` and refresh after replay to see the new events and counts.

## Training smoke workflow

This exercises dataset prep, training, export, and evaluation with synthetic color crops. It is not accuracy evidence.

```powershell
py -m training.make_sample_dataset --output data/sample_dataset
py -m training.prepare_dataset --input data/sample_dataset/manifest.csv --output data/dataset --authorization synthetic-smoke-only
py -m training.train --manifest data/dataset/manifest.csv --version hist-ppe-v1 --output data/models/hist-ppe-v1
py -m training.evaluate_model --model data/models/hist-ppe-v1 --manifest data/dataset/manifest.csv --split test
```

For real footage, follow `training/DATASET.md` and `training/LABEL_GUIDE.md`. The artifact is a region classifier; detector/tracker integration is still deferred.

## Docker Compose

```powershell
docker compose -f deployment/docker-compose.yml --env-file deployment/.env.example up --build
```

This starts PostgreSQL, the API, the replay worker, and the dashboard.

## Verification

```powershell
py -m pytest -q
py -m ruff check .
py -m mypy api worker tests training
```

## Layout

- `worker/` — frame sources, model adapters, logic, event publishing, health, replay engine.
- `api/` — FastAPI application, SQLAlchemy models, routes, services, auth, Alembic migrations.
- `dashboard/` — React + Vite dashboard.
- `deployment/` — Dockerfiles and Compose configuration.
- `tests/` — unit and integration tests.
- `training/` — label guide, dataset prep, baseline trainer, evaluator, and results.
- `configs/` — example camera and rule configurations without secrets.
