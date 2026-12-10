# Operator Runbook — Offline MVP

## Start locally

Start the API first, then the replay worker, then the dashboard. No Docker or `.env` file is needed.

Terminal 1 — API:

```powershell
py -m pip install -r requirements.txt -r requirements-dev.txt
py -m uvicorn api.app:app --reload --port 8000
```

Use `X-API-Key: dev-key` for development requests. Change `API_KEY` in the environment before any non-local deployment.

Terminal 2 — replay:

```powershell
py -m worker.main --camera-id cam-pilot-01 --duration 30 --fps 5 --output data/events.jsonl
```

The replay publishes events to the API and appends them to `data/events.jsonl`. It prints `api_accepted` and `api_duplicates` in the summary. If the API is down, the worker exits with a start command hint. Use `--api-url`, `--api-key`, or `--no-api` to override this behavior.

Terminal 3 — dashboard:

```powershell
cd dashboard
npm install
npm run dev
```

Open `http://localhost:5173` and refresh after replay to see the new events and counts.

## Apply migrations

```powershell
py -m alembic upgrade head
```

For local development, `api.app` also calls `Base.metadata.create_all` and seeds demo data on startup.

## Train and evaluate a baseline

```powershell
py -m training.make_sample_dataset --output data/sample_dataset
py -m training.prepare_dataset --input data/sample_dataset/manifest.csv --output data/dataset --authorization synthetic-smoke-only
py -m training.train --manifest data/dataset/manifest.csv --version hist-ppe-v1 --output data/models/hist-ppe-v1
py -m training.evaluate_model --model data/models/hist-ppe-v1 --manifest data/dataset/manifest.csv --split test
```

Artifacts stay under `data/` and are ignored by Git. Real datasets require an authorization reference and sign-off in `training/DATASET.md`.

## Review an event

```powershell
curl -X POST http://localhost:8000/api/v1/events/{event_id}/review `
  -H "X-API-Key: dev-key" -H "X-Role: reviewer" `
  -H "Content-Type: application/json" `
  -d '{"reviewer":"alice","disposition":"correct","reason":"verified"}'
```

## Export data

- Events: `GET /api/v1/exports/events.csv`
- Counts: `GET /api/v1/exports/counts.csv`

Both endpoints accept the same filters as their list endpoints.

## Degraded behavior

- `/health/live` checks process liveness.
- `/health/ready` checks database connectivity.
- The dashboard shows a stale banner until readiness succeeds.
- Missing inference must never be displayed as zero violations.

## Known limits

No live camera, real model, or snapshot storage exists in this skeleton. Do not use it for operational decisions.
