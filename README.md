# Kitchen Vision

An **assistive computer-vision monitoring platform** for commercial and central kitchens. Kitchen Vision monitors worker PPE compliance (`hair_cover`, `gloves`, `mask`), counts utensils (`cup`, `plate`, `plate_stack`) using per-camera line-crossing or zone rules, and supports **image analysis, real-time frame-by-frame video detection, and downloadable annotated `.mp4` videos**.

> **Responsible AI & Scope Note:** Kitchen Vision is an assistive monitoring tool—never automated staff discipline or facial recognition. Insufficient visual evidence abstains as `not_assessable` / `unclear` rather than emitting false violations. Built-in preview detection uses OpenCV (`HOG + face cascade + contour`) and a baseline region classifier; production accuracy requires authorized kitchen footage, license sign-off (`training/LICENSES.md`), fine-tuned weights, and shadow soak validation (`docs/SIGN_OFF_CHECKLIST.md`).

---

## Visual Showcase (After Processing)

### 1. Dashboard Overview
Real-time operational summary with camera readiness, violation/unclear counts, pending reviews, and utensil totals.

![Kitchen Vision Dashboard Overview](docs/assets/dashboard_overview.png)

### 2. Processed Kitchen Image Output
Uploading a kitchen image runs numeric camera feasibility checks (resolution, sharpness, blur), detects people/utensils, draws overlays, stores the annotated output in encrypted private storage, and persists counts/events.

![Processed Real Kitchen Image](docs/assets/processed_kitchen_image.png)

### 3. Live Frame-by-Frame Central Kitchen Video Detection
Uploading a video streams live annotated frames (`POST /api/v1/analyze/stream`, NDJSON) with a `LIVE` status badge, progress bar, per-camera ephemeral tracking (`IoUTracker`), live running line-crossing counts, and a live event feed.

![Live Central Kitchen Video Detection](docs/assets/central_kitchen_live_video.png)

### 4. Downloadable Processed Video (`.mp4`) & Annotated Frame (`.jpg`)
After video processing completes, download the fully annotated `.mp4` video (with bounding boxes, track IDs, counting line, and count HUD burned into every frame) or the annotated `.jpg` keyframe via short-lived signed URLs.

![Live Video Processing with MP4 and JPG Download Buttons](docs/assets/live_video_download.png)

---

## Key Capabilities

- **Image & Live Video Detection (`Analyze` tab + `/api/v1/analyze/*`):**
  - Upload images (`.jpg`, `.jpeg`, `.png`, `.webp`, `.bmp`) or videos (`.mp4`, `.avi`, `.mov`, `.mkv`, `.webm`, up to 50 MB).
  - Real-time NDJSON frame-by-frame live video detection streaming with **Stop Stream** cancellation.
  - Automatic annotated `.mp4` video recording and `.jpg` keyframe capture stored encrypted at rest (Fernet + SHA-256) and downloadable via short-lived signed links (`<= 5 min`).
- **Temporal PPE State Machine & Utensil Counting (`worker/`):**
  - Timestamp-based PPE state machine (`OBSERVING`, `SUSPECTED`, `COMPLIANT`, `COOLDOWN`, `UNCLEAR`) with visibility gates, minimum pixel-area gates, grace periods, and cooldowns.
  - Per-class `LineCounter` (`line_crossing`) and `ZoneCounter` (`zone_entry`, `zone_occupancy`) with YAML rule configs (`configs/rules.example.yaml`, `configs/cameras.example.yaml`).
  - Two-stage ByteTrack-style per-camera `IoUTracker`, framework-neutral `TrackedPersonPPEAdapter` / `TrackedUtensilAdapter`, isolated RTSP reconnect reader with credential redaction, bounded latest-frame queues, and Prometheus worker metrics.
- **Authenticated FastAPI Backend & Persistence (`api/`):**
  - Argon2id user passwords + HS256 JWT authentication, server-derived RBAC (`viewer`, `reviewer`, `admin`), DB-backed scoped `ServiceToken` identities (`ingest`, `scheduler`, `readonly`), login rate limiting, and full `audit_log`.
  - Encrypted private evidence storage with automated retention cleanup (`api/jobs/retention.py`).
  - Model release lifecycle registry (`/api/v1/models`: shadow-gated promotion & atomic rollback).
  - Filtered CSV exports, timezone-aware scheduled email report runner (`api/jobs/scheduler.py`), and Prometheus `/metrics`.
  - SQLite for local development; PostgreSQL 16 + Alembic migrations (`0001`–`0003`) for Docker/production.
- **Interactive React + TypeScript Dashboard (`dashboard/`):**
  - Role-aware tabs: **Overview**, **Analyze**, **Events** (with Event Detail & Review Drawer + signed evidence preview), **Counts** (15m/1h/1d bar charts + semantic mode table), **Cameras** (health history + interactive SVG line/polygon ROI editor), **Reports** (CSV exports & schedules), and **Admin** (users, service tokens, audit log).
- **Stage 3–4 ML Data & Evaluation Toolkit (`training/`):**
  - Camera feasibility audit (`camera_audit.py`), frame extraction & deduplication (`extract_frames.py`), CVAT XML & Label Studio JSON importer (`import_annotations.py`), Inter-Annotator Agreement (`iaa.py`: Cohen's kappa & Krippendorff's alpha), clip-level dataset preparation & validation (`prepare_dataset.py`, `validate_dataset.py`), baseline training (`train.py`), held-out evaluation (`evaluate_model.py`), and clip regression (`video_regression.py`).

---

## Quick Start (Local Development)

No Docker or `.env` file is required for local development. Run three terminals from the repository root:

### Terminal 1 — Start the FastAPI Backend

```powershell
py -m pip install -r requirements.txt -r requirements-dev.txt
py -m uvicorn api.app:app --reload --port 8000
```

- API docs (Swagger): `http://localhost:8000/docs`
- Prometheus metrics: `http://localhost:8000/metrics`
- Seeded local demo accounts:
  - **Admin:** `admin` / `admin123`
  - **Reviewer:** `reviewer` / `reviewer123`
  - **Viewer:** `viewer` / `viewer123`
- Default development API key (for local worker CLI): `dev-key`

### Terminal 2 — Run Synthetic Replay (Optional Demo Data)

```powershell
py -m worker.main --duration 30 --fps 5 --rules-config configs/rules.example.yaml --output data/events.jsonl
```

Publishes compliance, count, and camera health events to `http://localhost:8000` and appends them to `data/events.jsonl` (use `--no-api` for JSONL-only output or `--video <path>` to replay a local clip).

### Terminal 3 — Start the React Dashboard

```powershell
cd dashboard
npm install
npm run dev
```

Open `http://localhost:5173`, sign in with `admin` / `admin123`, and click the **Analyze** tab.

---

## How to Process Images & Videos and Download Results

### Option A — From the Dashboard (`Analyze` tab)
1. Open `http://localhost:5173` and navigate to **Analyze**.
2. Drag & drop or pick an image (`.jpg`, `.png`, `.webp`) or video (`.mp4`, `.webm`, `.avi`, `.mov`, `.mkv`).
3. Choose the **Target Camera**, **Video Sample FPS** (e.g., `1.5`–`3`), and whether to **Save emitted events & counts to dashboard** (available to `reviewer` and `admin`).
4. For videos, keep **Live frame-by-frame detection stream** checked and click **Start Live Video Detection** to watch detections, bounding boxes, and running utensil counts stream live (use **Stop Stream** anytime to cancel).
5. When processing finishes:
   - Click **Download Processed Video (.mp4)** to download the full annotated video (`annotated_<name>.mp4`).
   - Click **Download Frame (.jpg)** to download the best annotated keyframe.
   - Switch to **Overview**, **Events**, or **Counts** to view persisted records.

### Option B — Via REST API (`curl` / HTTP client)

1. Authenticate to obtain a JWT bearer token:
   ```powershell
   curl -X POST http://localhost:8000/api/v1/auth/login `
     -H "Content-Type: application/json" `
     -d '{"username":"admin","password":"admin123"}'
   ```
2. Process an image or video in batch mode (`POST /api/v1/analyze/media`):
   ```powershell
   curl -X POST http://localhost:8000/api/v1/analyze/media `
     -H "Authorization: Bearer <ACCESS_TOKEN>" `
     -F "file=@path/to/kitchen_clip.mp4" `
     -F "camera_id=cam-pilot-01" `
     -F "sample_fps=2.0" `
     -F "persist=true"
   ```
   The JSON response includes signed short-lived URLs:
   - `annotated_preview_url` — download/view annotated `.jpg` keyframe
   - `annotated_video_url` — download full processed `.mp4` (`Content-Disposition: attachment`)
3. Stream live frame-by-frame detection (`POST /api/v1/analyze/stream`, returns `application/x-ndjson`):
   ```powershell
   curl -N -X POST http://localhost:8000/api/v1/analyze/stream `
     -H "Authorization: Bearer <ACCESS_TOKEN>" `
     -F "file=@path/to/kitchen_clip.mp4" `
     -F "camera_id=cam-pilot-01" `
     -F "sample_fps=3.0"
   ```

---

## Stage 3–4 Data Readiness & Training CLI

### Camera Feasibility Audit & Dataset Preparation (Real Footage)

```powershell
# 1. Numeric camera feasibility gate (resolution, FPS, sharpness, blur)
py -m training.camera_audit --video data/footage/cam01.mp4 --camera-id cam-pilot-01 --md-out data/audits/cam01.md

# 2. Extract and deduplicate frames for CVAT / Label Studio
py -m training.extract_frames --video data/footage/cam01.mp4 --camera-id cam-pilot-01 --output data/extracted --fps 1.0

# 3. Import Label Studio JSON or CVAT XML exports
py -m training.import_annotations --input data/exports/label_studio.json --format label_studio --output data/annotations/manifest.csv

# 4. Verify Inter-Annotator Agreement (kappa >= 0.75 or alpha >= 0.80)
py -m training.iaa --annotator-a data/annotations/double_a.csv --annotator-b data/annotations/double_b.csv

# 5. Deterministic clip-level split & leakage/volume validation
py -m training.prepare_dataset --input data/annotations/manifest.csv --output data/dataset --authorization "authorized-client-footage"
py -m training.validate_dataset --manifest data/dataset/manifest.csv --strict-volume
```

### Synthetic Smoke Training Workflow

```powershell
py -m training.make_sample_dataset --output data/sample_dataset
py -m training.prepare_dataset --input data/sample_dataset/manifest.csv --output data/dataset --authorization synthetic-smoke-only
py -m training.train --manifest data/dataset/manifest.csv --version hist-ppe-v1 --output data/models/hist-ppe-v1
py -m training.evaluate_model --model data/models/hist-ppe-v1 --manifest data/dataset/manifest.csv --split test
```

---

## Docker Compose

```powershell
docker compose -f deployment/docker-compose.yml --env-file deployment/.env.example up --build
```

Starts PostgreSQL 16, FastAPI (`:8000`), replay worker, and Nginx-proxied React dashboard (`:5173`, with `proxy_buffering off` for live video streaming).

---

## Verification & Quality Gates

```powershell
py -m pytest -q
py -m ruff check .
py -m mypy api worker tests training
py -m alembic upgrade head
cd dashboard; npm run build
```

---

## Documentation & Repository Layout

- **Specifications & Plans (`docs/`):**
  - `docs/SRS.md` — Software Requirements Specification
  - `docs/SDS.md` — Software Design Specification
  - `docs/IMPLEMENTATION_PLAN.md` — Staged execution roadmap (Stages 1–6)
  - `docs/Kitchen_Vision_Plan.md` — Canonical system & CV lifecycle specification
  - `docs/DECISIONS.md` — Technical decision log
  - `docs/SIGN_OFF_CHECKLIST.md` — Client kickoff & Phase 0–2 gate checklist
  - `docs/RUNBOOK.md` — Operator runbook
- **Code & Governance:**
  - `api/` — FastAPI app, Argon2/JWT auth, RBAC, encrypted evidence store, media processing & streaming, model registry, report scheduler, Alembic migrations, `/metrics`
  - `worker/` — Replay & RTSP reconnect readers, `IoUTracker`, model adapters, PPE state machine, line/zone counters, bounded queue scheduler, health & metrics
  - `dashboard/` — React 18 + TypeScript + Vite dashboard
  - `training/` — Camera audit, frame extractor, annotation importer, IAA calculator, validator, trainer, evaluator, `DATASET.md`, `LABEL_GUIDE.md`, `LICENSES.md`, `RESULTS.md`
  - `deployment/` — Dockerfiles, `nginx.conf`, `docker-compose.yml`, `.env.example`
  - `configs/` — Example camera, rule, and license templates without secrets
  - `tests/` — Unit and integration test suites
