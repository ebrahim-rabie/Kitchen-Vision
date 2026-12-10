# Software Design Specification (SDS)
## Kitchen Vision System

**Document Version:** 1.0  
**Status:** Active — Reflects current repository architecture (`v0.1.0`) and target design in `docs/Kitchen_Vision_Plan.md`  
**Standard Basis:** IEEE 1016  

---

## 1. Introduction

### 1.1 Purpose
This Software Design Specification (SDS) describes the software architecture, component boundaries, algorithms, data models, interfaces, deployment topology, and operational design of the **Kitchen Vision System**. It complements `docs/SRS.md` by detailing **how** requirements are implemented in the current offline MVP and **how** deferred production capabilities fit cleanly into the same architecture.

### 1.2 Implementation Status Convention
Design sections explicitly differentiate:
- **Implemented (MVP):** Currently built in `api/`, `worker/`, `dashboard/`, `training/`, and `deployment/`.
- **Target Design:** Architectural extensions planned for live RTSP shadow deployment and production (Phases 7–9).

### 1.3 Core Architectural Principles
1. **Modular monolith + isolated workers:** Keep API, persistence, and dashboard simple to deploy while allowing camera workers to restart and scale independently.
2. **Framework-neutral CV adapters:** Isolate detection, tracking, and classification behind typed Python protocols so models can be swapped without modifying state machines, APIs, or UI.
3. **Abstention as a first-class design path:** Visibility and quality gates sit ahead of temporal decisions so missing evidence routes to `UNCLEAR`, never `VIOLATION`.
4. **Idempotency end-to-end:** Deterministic SHA-256 event keys make worker retries and replay safe across both JSONL and relational storage.
5. **Fail-closed operational visibility:** Health states are explicit in worker memory, DB history, API readiness probes, and dashboard banners.

### 1.4 References
- `docs/SRS.md` — Software Requirements Specification.
- `docs/Kitchen_Vision_Plan.md` — Canonical architecture, CV lifecycle, and phase plan.
- `docs/DECISIONS.md` — Recorded technical decisions and open client sign-offs.
- `docs/RUNBOOK.md` — Local startup, verification, and operational procedures.

---

## 2. System Architecture

### 2.1 Target Production System Architecture

```mermaid
flowchart LR
  CAM["RTSP Cameras"] --> DEC["Per-Camera Decoder & Reconnect Loop"]
  DEC --> Q["Bounded Latest-Frame Queues"]
  Q --> SCHED["GPU Inference Scheduler"]
  SCHED --> M1["Person & PPE Adapter"]
  SCHED --> M2["Utensil Detector Adapter"]
  M1 --> T1["Person Tracker & PPEStateMachine"]
  M2 --> T2["Utensil Tracker & Line/Zone Counter"]
  T1 --> PUB["Idempotent Event & Evidence Publisher"]
  T2 --> PUB
  DEC --> HM["HealthMonitor"]
  PUB --> API["FastAPI Service"]
  HM --> API
  API --> DB[("PostgreSQL")]
  PUB --> OBJ[("Private Snapshot Storage")]
  API --> OBJ
  UI["React + Vite Dashboard"] --> API
  JOBS["Report Scheduler"] --> DB
  JOBS --> NOTIF["Email / Later WhatsApp"]
  API --> AUTH["OIDC / RBAC"]
```

### 2.2 Current Offline MVP Runtime Architecture

```mermaid
flowchart LR
  SRC["SyntheticFrameSource / VideoFrameSource"] --> ENG["ReplayEngine (worker/replay.py)"]
  ENG --> MOCK1["MockPersonPPEModel"]
  ENG --> MOCK2["MockUtensilModel"]
  MOCK1 --> SM["PPEStateMachine"]
  MOCK2 --> LC["LineCounter"]
  ENG --> HM["HealthMonitor (in-memory)"]
  SM --> MP["MultiPublisher"]
  LC --> MP
  MP --> JSONL["JsonlPublisher (data/events.jsonl)"]
  MP --> HTTP["HttpPublisher (POST /api/v1/ingest/*)"]
  HTTP --> API["FastAPI (api/app.py)"]
  API --> STORE["Store Service (api/services/store.py)"]
  STORE --> DB[("SQLite locally / PostgreSQL in Compose")]
  UI["React SPA (dashboard/)"] --> API
```

### 2.3 Repository Module Map

| Package / Directory | Responsibility | Status |
|---|---|---|
| `worker/ingest/` | Frame source protocol, synthetic generator, OpenCV video reader (`replay.py`). | Implemented (MVP); RTSP reader deferred |
| `worker/pipeline/` | Immutable frame and perception dataclasses (`frame_types.py`). | Implemented (MVP); GPU scheduler deferred |
| `worker/models/` | `PersonPPEModel` / `UtensilModel` protocols (`registry.py`), mock models (`mock_models.py`), statistical region adapter (`statistical.py`). | Implemented (MVP); deep-learning adapters deferred |
| `worker/logic/` | `PPEStateMachine`, `LineCounter`, `ZoneCounter`, `CountEventDraft`, SHA-256 `idempotency_key`. | Implemented (MVP) |
| `worker/publisher/` | `EventPublisher` protocol, `InMemoryPublisher`, `JsonlPublisher`, `HttpPublisher`, `MultiPublisher`. | Implemented (MVP); snapshot uploader deferred |
| `worker/health.py` | Per-camera `HealthMonitor` state & timeout transitions. | Implemented (MVP); API push deferred |
| `worker/replay.py`, `worker/main.py` | Orchestration loop (`ReplayEngine`) and CLI entry point. | Implemented (MVP) |
| `api/app.py`, `api/config.py` | FastAPI wiring, startup lifespan, environment-based settings. | Implemented (MVP) |
| `api/auth/security.py` | `Identity` extraction and role dependencies (`require_identity`, `require_reviewer`, `require_admin`). | Partial (MVP — API key + header role) |
| `api/db/` | SQLAlchemy 2.0 ORM (`models.py`), engine/session (`session.py`), Alembic migration (`0001_initial.py`). | Implemented (MVP) |
| `api/routes/` | Versioned HTTP routers (`health`, `auth`, `cameras`, `events`, `counts`, `exports`, `ingest`, `report_schedules`). | Implemented (MVP) |
| `api/services/store.py` | Transactional query, demo seed, review/audit, and idempotent ingest logic. | Implemented (MVP) |
| `api/schemas.py` | Pydantic v2 request/response DTOs and generic `Page[T]`. | Implemented (MVP) |
| `api/jobs/scheduler.py` | Report schedule runner interface. | Stub (MVP) |
| `dashboard/src/` | React SPA (`App.tsx`, `api.ts`, `main.tsx`, `styles.css`). | Partial (MVP skeleton) |
| `training/` | Synthetic data generator, manifest prep/splitting, `StatisticalPPEModel` training, evaluation, and `RESULTS.md` updater. | Implemented (MVP baseline) |
| `configs/`, `deployment/` | Example YAML configs, Dockerfiles, and `docker-compose.yml`. | Implemented (MVP) |

---

## 3. Component Design — Worker & CV Pipeline (`worker/`)

### 3.1 Frame Ingestion (`worker/ingest/replay.py`)
- **`FrameSource` Protocol:** Exposes `camera_id: str` and `frames() -> Iterator[Frame]`.
- **`SyntheticFrameSource` (Implemented):** Generates deterministic UTC-timestamped frames over `(duration_seconds * fps)` steps without image payloads.
- **`VideoFrameSource` (Implemented):** Reads local video files via `cv2.VideoCapture`, downsampling to target `fps` via frame-index striding and deriving timestamps from `CAP_PROP_POS_MSEC`.
- **Target RTSP Decoder (Deferred):** One isolated reader process/thread per camera using FFmpeg-backed RTSP/TCP with exponential reconnect backoff, writing only the newest frame into a bounded queue (size 1–2) so inference slowdowns drop stale frames instead of growing latency.

### 3.2 Typed Perception Contracts (`worker/pipeline/frame_types.py`)
All worker stages exchange frozen dataclasses independent of ML frameworks:
- `Frame(camera_id, timestamp, image)`
- `BodyRegionObservation(name, bbox, visibility, area_pixels)`
- `PPEPrediction(state, confidence, evidence_bbox)`
- `PersonObservation(track_id, bbox, person_confidence, regions, ppe)`
- `UtensilObservation(track_id, class_name, bbox, confidence)`
- `FrameResult(camera_id, timestamp, model_version, config_version, people, utensils)`

### 3.3 Model Adapters (`worker/models/`)
- **`PersonPPEModel` & `UtensilModel` Protocols (`registry.py`):** Each defines `version: str` and `predict(frame)`.
- **MVP Implementations:**
  - `MockPersonPPEModel` (`mock-person-ppe-v1`): Emits deterministic `person-1` observations (hair cover present, gloves absent between `8s..14s`, mask `not_assessable`).
  - `MockUtensilModel` (`mock-utensil-v1`): Moves `cup-1` across `y = 0` in the positive direction and `plate-1` in the negative direction.
  - `StatisticalRegionClassifier` (`statistical.py`): Wraps `training.model.StatisticalPPEModel` to classify image crops for a given `(image, bbox, item)`.
- **Target Adapters (Deferred):** Separate person/body-region detector + PPE region classifier + per-camera ByteTrack tracker, and a separate utensil detector + tracker, running on PyTorch or ONNX Runtime behind the same protocols.

### 3.4 Temporal PPE State Machine (`worker/logic/ppe_state_machine.py`)
State is keyed per `(camera_id, track_id, item)` and evaluated strictly using observation timestamps (`datetime`), making behavior invariant to variable FPS.

```mermaid
stateDiagram-v2
  [*] --> OBSERVING: first observation
  OBSERVING --> UNCLEAR: not assessable / low confidence / stale
  COMPLIANT --> UNCLEAR: not assessable / low confidence / stale
  SUSPECTED --> UNCLEAR: not assessable / low confidence / stale
  UNCLEAR --> OBSERVING: assessable observation resumes

  OBSERVING --> COMPLIANT: present >= min_evidence_seconds (emit compliant)
  UNCLEAR --> COMPLIANT: present >= min_evidence_seconds (emit compliant)

  OBSERVING --> SUSPECTED: absent observed
  COMPLIANT --> SUSPECTED: absent observed
  UNCLEAR --> SUSPECTED: absent observed

  SUSPECTED --> COMPLIANT: present >= min_evidence_seconds (emit compliant)
  SUSPECTED --> COOLDOWN: absent >= grace_seconds (emit violation)
  COOLDOWN --> OBSERVING: now >= cooldown_until
```

**Assessability Gate (evaluated before state transitions):**
An observation is assessable if and only if:
1. `region_visible == True` (`visibility in {"visible", "partly_visible"}`),
2. `min_pixel_ok == True` (`area_pixels >= item min_pixels`, defaults: `head = 1200`, `hands = 625`),
3. `state not in {"not_assessable", "not_applicable"}`, and
4. `confidence >= min_confidence` (default `0.6`).

**Default Timers:**
- `min_evidence_seconds = 2.0`
- `grace_seconds = 3.0`
- `cooldown_seconds = 30.0`
- `max_stale_seconds = 5.0` (checked via `expire(now)`; active `COOLDOWN` states are preserved across expiration).

### 3.5 Utensil Counting Algorithms (`worker/logic/`)

#### Line Crossing (`line_counter.py`)
- Computes bounding-box center `((x1 + x2) / 2, (y1 + y2) / 2)` and signed perpendicular distance to `Line(start, end)`:
  `signed_distance = (dx * (py - y1) - dy * (px - x1)) / hypot(dx, dy)`.
- Dead-band margin `margin_px` (default `5.0 px`) suppresses jitter near the line (`side` returns `1`, `-1`, or `None`).
- Hysteresis: track must first establish a side (`side_since`), then remain on the opposite side (`candidate_since`) for at least `stability_seconds` (default `0.5s`).
- Marks track `counted = True` after crossing and emits a `CountEventDraft` only if crossing direction matches `self.direction` (`positive`, `negative`, or `both`).

#### Zone Entry & Occupancy (`zone_counter.py`)
- Uses ray-casting (`point_in_polygon`) on bounding-box center against a polygon of `>= 3` vertices.
- **Zone Entry (`update`):** Tracks must be outside, then remain inside for `dwell_seconds` (default `1.0s`); counted at most once per track.
- **Zone Occupancy (`snapshot`):** Produces a non-cumulative point-in-time `CountEventDraft` with `count = len(tracks)`, `mode = "zone_occupancy"`, and an idempotency key bucketed by `int(timestamp.timestamp()) // bucket_seconds` (default `900s` = 15 minutes).

### 3.6 Camera Health Monitor (`worker/health.py`)
Maintains per-camera `CameraHealth(camera_id, state, last_frame_at, last_update_at, reconnect_attempts, stale_frames_dropped)`:
- `update(camera_id, timestamp, stale)`: sets state to `"degraded"` if stale (incrementing `stale_frames_dropped`), otherwise `"online"`.
- `record_reconnect(camera_id)`: increments `reconnect_attempts` and sets `"degraded"`.
- `expire(now)`: transitions any camera silent for `> timeout_seconds` (default `10.0s`) to `"offline"`.

### 3.7 Event Publishing & Idempotency (`worker/publisher/`, `worker/logic/ids.py`)
- **Idempotency Key Formula:** `sha256("|".join(parts))`:
  - Compliance events: `(camera_id, track_id, item, status, occurred_at.isoformat(), model_version, config_version)`
  - Line crossing events: `(camera_id, track_id, class_name, "line_crossing", direction, occurred_at.isoformat(), model_version, config_version)`
  - Zone entry events: `(camera_id, track_id, class_name, "zone_entry", occurred_at.isoformat(), model_version, config_version)`
  - Zone occupancy snapshots: `(camera_id, class_name, "zone_occupancy", bucket_index, model_version, config_version)`
- **Publishers:** `MultiPublisher` fans out to `JsonlPublisher` (append-only newline JSON) and `HttpPublisher` (buffers batches in memory and `POST`s on `flush()` to `/api/v1/ingest/compliance-events` and `/api/v1/ingest/count-events`, raising `ApiPublishError` on HTTP failure).

---

## 4. Component Design — Backend API & Persistence (`api/`)

### 4.1 Application Lifecycle (`api/app.py`, `api/db/session.py`)
- Uses FastAPI's async `lifespan` context manager to call `init_db()` (`Base.metadata.create_all`) and `seed_demo_data()` (idempotent seed creating `Main site`, `cam-pilot-01`, `rules-v1`, sample events/buckets, and an initial online health record if `sites` is empty).
- Mounts `health.router` at root and `auth`, `cameras`, `events`, `evidence_router`, `counts`, `exports`, `ingest`, and `report_schedules` under `/api/v1`.

### 4.2 Authentication and RBAC (`api/auth/security.py`)
- **Current MVP:** `require_identity` reads `X-API-Key` or `Authorization: Bearer <token>`, validates against `settings.API_KEY` (default `"dev-key"`), and builds `Identity(name="api-key", role=x_role)` from the `X-Role` header (default `"viewer"`).
  - `require_reviewer`: enforces `role in {"reviewer", "admin"}` (HTTP 403 otherwise).
  - `require_admin`: enforces `role == "admin"` (HTTP 403 otherwise).
- **Target Design (Deferred):** Replace shared API key + trusted role header with OIDC JWT verification (or local Argon2 credentials + signed 15-minute JWTs), MFA for administrators, server-derived role claims, and scoped service tokens for worker/scheduler calls.

### 4.3 Event Ingestion & Dashboard Query Sequence

```mermaid
sequenceDiagram
  participant W as Worker (HttpPublisher)
  participant API as FastAPI Router
  participant S as Store Service
  participant DB as SQLite / PostgreSQL
  participant UI as React Dashboard

  W->>API: POST /api/v1/ingest/compliance-events (X-API-Key)
  API->>S: ingest_compliance_event(db, payload)
  S->>DB: Verify Camera exists; check ComplianceEvent by idempotency_key
  alt New Event
    S->>DB: INSERT compliance_events
    S-->>API: (event, inserted=True)
  else Duplicate Key
    S-->>API: (existing, inserted=False)
  end
  API-->>W: 200 {accepted, duplicates}

  W->>API: POST /api/v1/ingest/count-events (X-API-Key)
  API->>S: ingest_count_event(db, payload)
  S->>DB: Verify Camera; deduplicate CountEvent; upsert CountBucket
  API-->>W: 200 {accepted, duplicates}

  UI->>API: GET /health/ready, /cameras, /events, /counts/summary
  API->>DB: Filtered queries (UTC ordered)
  API-->>UI: JSON pages & summaries
```

### 4.4 Database Schema Design (`api/db/models.py`)

```mermaid
erDiagram
  SITES ||--o{ CAMERAS : owns
  CAMERAS ||--o{ CAMERA_CONFIGS : has
  CAMERAS ||--o{ COMPLIANCE_EVENTS : emits
  CAMERAS ||--o{ COUNT_EVENTS : emits
  CAMERAS ||--o{ COUNT_BUCKETS : aggregates
  CAMERAS ||--o{ CAMERA_HEALTH_EVENTS : reports
  COMPLIANCE_EVENTS ||--o{ REVIEW_FEEDBACK : receives

  SITES {
    int id PK
    string name UK
    string timezone
    int retention_days
  }
  CAMERAS {
    string id PK
    int site_id FK
    string name
    string rtsp_secret_ref
    bool active
    string resolution
    float fps
    string sampling_profile
  }
  CAMERA_CONFIGS {
    int id PK
    string camera_id FK
    string version
    text rules_json
    datetime effective_at
    bool active
  }
  MODEL_RELEASES {
    string id PK
    string task
    string version
    string checksum
    string status
    text metrics_json
    text license_json
    datetime created_at
  }
  COMPLIANCE_EVENTS {
    string id PK "idempotency_key"
    string camera_id FK
    datetime occurred_at "indexed"
    string track_id
    string item
    string status
    float confidence
    string model_version
    string config_version
    string evidence_key
    string review_state
    datetime created_at
  }
  COUNT_EVENTS {
    string id PK "idempotency_key"
    string camera_id FK
    datetime occurred_at "indexed"
    string track_id
    string class_name
    string mode
    string direction
    int count
    float confidence
    string model_version
    string config_version
  }
  COUNT_BUCKETS {
    int id PK
    string camera_id FK
    datetime bucket_start "indexed"
    string class_name
    string mode
    int count
    int uncertain_count
  }
  CAMERA_HEALTH_EVENTS {
    int id PK
    string camera_id FK
    string state
    string reason
    datetime occurred_at "indexed"
  }
  REVIEW_FEEDBACK {
    int id PK
    string event_id FK
    string reviewer
    string disposition
    text reason
    datetime occurred_at
  }
  REPORT_SCHEDULES {
    string id PK
    string owner
    string channel
    string recipient_ref
    string timezone
    string recurrence
    text filters_json
    bool enabled
  }
  AUDIT_LOG {
    int id PK
    string actor
    string action
    string target
    string request_id
    datetime occurred_at
  }
```

**Key Persistence Decisions:**
- `compliance_events.id` and `count_events.id` directly store the SHA-256 `idempotency_key`, giving primary-key uniqueness and O(1) duplicate lookup via `db.get(...)`.
- `ingest_count_event` updates `count_buckets` in the same transaction as `count_events`, incrementing `uncertain_count` whenever `confidence < 0.6`.
- `review_event` atomically updates `compliance_events.review_state = "reviewed"` and inserts append-only rows into both `review_feedback` and `audit_log`.
- Schema migrations are managed via Alembic (`alembic.ini`, `api/db/migrations/versions/0001_initial.py`).

### 4.5 Evidence Storage & Delivery Design
- **MVP (`api/routes/events.py`):** `GET /api/v1/evidence/{opaque_key}` authenticates the request and returns `{opaque_key, expires_in, content_url}` using `EVIDENCE_URL_TTL_SECONDS` (default `300`).
- **Target Design (Deferred):** Worker writes up to three violation frames (pre/on/post, JPEG <= 1280px, SHA-256 checksummed) to encrypted private object storage / volume under UUID keys. API authorizes caller per site/camera and returns short-lived presigned URLs or streams bytes directly while logging access to `audit_log`. A scheduled retention job purges expired snapshots after `sites.retention_days` (default `30`).

### 4.6 Report Scheduling Design (`api/jobs/scheduler.py`)
- **MVP:** Stub functions `run_pending_schedules()` and `next_run_at()`. Schedule definitions are persisted in `report_schedules`.
- **Target Design (Deferred):** Single-instance APScheduler (upgradable to Celery/Temporal/PostgreSQL job queue for multi-replica HA) that resolves recipient secrets, queries bounded UTC ranges converted to schedule `timezone`, generates CSV/PDF attachments, dispatches via SMTP (or approved WhatsApp templates), and records delivery audit logs with duplicate-send guards.

---

## 5. Component Design — Web Dashboard (`dashboard/`)

### 5.1 Current SPA Architecture
- **Stack:** React 18, TypeScript 5.5, Vite 5 (`dashboard/package.json`).
- **API Client (`dashboard/src/api.ts`):** Reads `VITE_API_BASE_URL` and `VITE_API_KEY` (default `"dev-key"`), attaches `X-API-Key`, and fetches:
  - `/health/ready`
  - `/api/v1/cameras`
  - `/api/v1/events?page_size=100`
  - `/api/v1/counts/summary`
- **Views (`dashboard/src/App.tsx`):** Single-load `Promise.all` state driving 5 tabs (`overview`, `events`, `counts`, `cameras`, `reports`).
- **Degraded UX Pattern:** Displays a persistent warning banner (`"Camera or inference health is not current. Missing data is not zero violations."`) whenever `/health/ready` fails or returns non-ready.

### 5.2 Target Dashboard Enhancements (Deferred)
- Authentication login/OIDC session flow and role-aware controls.
- Filter controls (site, camera, item, status, date/time range) wired to backend query parameters and direct CSV export downloads.
- Event inspection drawer showing model/config version, evidence frames, and reviewer disposition submission (`POST /api/v1/events/{id}/review`).
- Time-series charts for counts with explicit counting-mode labels and uncertainty bands.
- Camera setup screen with live health history and interactive SVG/canvas line & polygon ROI editor.
- Admin/Audit screen for schedules, rule versions, and audit log inspection.

---

## 6. Component Design — ML Training & Evaluation Pipeline (`training/`)

### 6.1 Offline Pipeline Flow

```mermaid
flowchart LR
  GEN["make_sample_dataset.py (smoke only)"] --> RAW["Raw Manifest CSV + Images"]
  REAL["CVAT / Label Studio Export (real footage)"] --> RAW
  RAW --> PREP["prepare_dataset.py (validate + clip-level split)"]
  PREP --> DS["data/dataset/manifest.csv + splits.json"]
  DS --> TR["train.py (StatisticalPPEModel)"]
  TR --> ART["data/models/<version>/model.npz + metadata.json"]
  ART --> EV["evaluate_model.py (held-out split)"]
  DS --> EV
  EV --> MET["metrics-<split>.json"]
  EV --> RES["training/RESULTS.md (upserted table)"]
```

### 6.2 Dataset Preparation & Leakage Prevention (`training/dataset.py`, `prepare_dataset.py`)
- Requires an explicit `--authorization` flag to enforce provenance governance.
- Validates annotation schemas, labels (`training/labels.py`), and image existence.
- Splits deterministically by **clip/session** (never random frame-level splits across adjacent frames) using a fixed seed (`--seed 42`) into train/val/test ratios (`0.70 / 0.15 / 0.15`), recording SHA-256 source checksums in `splits.json`.

### 6.3 Baseline Region Classifier (`training/model.py`, `training/features.py`)
- **`StatisticalPPEModel`:** Computes per-`(item, state)` feature means and standard deviations over visible/partly-visible training crops.
- **Inference & Abstention:** Computes normalized RMS Mahalanobis-like distance `sqrt(mean(((x - mu) / sigma)^2))` to `present` and `absent` centroids, converts margin to confidence via logistic function `1 / (1 + exp(-4 * margin))`, and abstains (`"not_assessable"`) if `best_distance > 3.0` or `confidence < 0.55`.
- **Packaging:** Saves compressed `model.npz` (loaded with `allow_pickle=False`) plus `metadata.json` containing `version`, `source_checksum`, `label_guide_version`, `trained_rows`, and SHA-256 `checksum` of `model.npz`.

### 6.4 Target Deep-Learning & Model Release Design (Deferred)
- Separate training pipelines under `training/ppe/` and `training/utensils/` using license-approved detector/classifier backbones (benchmarking e.g. MMDetection Apache-2.0 vs. YOLO11).
- Threshold calibration performed strictly on validation clips and packaged separately from model weights.
- Immutable model release records persisted in `model_releases` (`status`: `candidate` -> `shadow` -> `active` -> `rolled_back`) so workers load pinned, checksum-verified versions.

---

## 7. Deployment, Configuration, and Operations Design

### 7.1 Container Topology (`deployment/docker-compose.yml`)

| Service | Image / Base | Ports | Notes |
|---|---|---|---|
| `postgres` | `postgres:16-alpine` | internal `5432` | Healthchecked (`pg_isready`), persistent `postgres_data` volume. |
| `api` | `python:3.12-slim` (`Dockerfile.api`) | `8000:8000` | Runs `uvicorn api.app:app`; depends on healthy `postgres`. |
| `worker` | `python:3.12-slim` (`Dockerfile.worker`) | none | Runs `worker.main` writing to `worker_data` volume and posting to `api`. |
| `dashboard` | Multi-stage `node:22-alpine` -> `nginx:alpine` (`Dockerfile.dashboard`) | `5173:80` | Serves compiled Vite static bundle. |

### 7.2 Configuration & Secrets
- **Environment variables (`api/config.py`, `deployment/.env.example`):** `DATABASE_URL`, `API_KEY`, `JWT_SECRET`, `TOKEN_TTL_SECONDS`, `EVIDENCE_URL_TTL_SECONDS`, `POSTGRES_PASSWORD`.
- **Declarative templates (`configs/`):** `cameras.example.yaml` (camera metadata + `rtsp_secret_ref` + task FPS sampling) and `rules.example.yaml` (per-item PPE pixel/grace/cooldown thresholds and per-class counting geometry/mode).

### 7.3 Failure Modes & Mitigation Matrix

| Failure Mode | Current MVP Behavior | Target Production Behavior |
|---|---|---|
| API unreachable during worker publish | `HttpPublisher` raises `ApiPublishError` with CLI startup hint; JSONL still written. | Bounded retry buffer or fail-closed degraded health alert without unbounded RAM growth. |
| Duplicate worker delivery | Deduplicated via SHA-256 PK in `store.py`; returns `duplicates` count. | Same, plus idempotent bucket aggregation across retries. |
| Database outage | `/health/ready` returns HTTP 500; dashboard shows degraded banner. | Readiness fails, orchestrator alerts operators, worker buffers boundedly or pauses. |
| Camera stream disconnect / corrupt frame | N/A (synthetic/local replay). | Per-camera isolation, RTSP exponential reconnect, `HealthMonitor` marks camera `offline` and publishes transition. |
| Slow GPU inference / OOM | N/A (CPU mock). | Bounded latest-frame queue drops stale frames; OOM triggers worker restart/batch reduction and `degraded` status. |
| Low visibility / small region / low confidence | State machine transitions to `UNCLEAR` and emits no violation. | Same; dashboard surfaces `unclear` rate alongside compliance counts. |

### 7.4 Verification & Quality Assurance Design
- **Unit Tests (`tests/unit/`):** `test_ppe_state_machine.py`, `test_line_counter.py`, `test_zone_counter.py`, `test_ids.py`, `test_http_publisher.py`, `test_training.py`.
- **Integration Tests (`tests/integration/`):** `test_api.py`, `test_ingest.py`, `test_replay.py`.
- **Static Checks (`pyproject.toml`):** `ruff check .` (rules `E, F, I, UP, B`, line length 100) and `mypy api worker tests training` (`check_untyped_defs = true`).

---

## 8. Known MVP Implementation Gaps & Technical Debt

The following concrete discrepancies between the current MVP code and the target design are tracked for upcoming phases:

1. **Count bucket granularity (`api/services/store.py`):** `ingest_count_event` currently truncates `bucket_start` to 1-minute intervals (`replace(second=0, microsecond=0)`), whereas the target plan specifies configurable 15-minute operational buckets.
2. **Schedule filter persistence (`api/services/store.py`):** `create_schedule` currently hardcodes `filters_json="{}"` instead of serializing `payload.filters` via `json.dumps(...)`.
3. **Ingest schema vs. `unclear` status (`api/schemas.py`):** `ComplianceEventIn.status` restricts input to `Literal["compliant", "violation"]`, whereas `seed_demo_data` and the dashboard track `"unclear"` compliance events. Align whether `unclear` events are ingested as events or aggregated separately.
4. **Static worker configuration (`worker/main.py`, `worker/replay.py`):** `ReplayEngine` uses default in-code `LineCounter` geometry and PPE thresholds rather than loading `configs/cameras.example.yaml` / `configs/rules.example.yaml` or `camera_configs` from the API.
5. **Docker worker API URL (`deployment/Dockerfile.worker`, `deployment/docker-compose.yml`):** `Dockerfile.worker` invokes `worker.main` without `--api-url http://api:8000`, so `HttpPublisher` defaults to `http://localhost:8000` inside the worker container unless overridden.
6. **Nginx API proxy (`deployment/Dockerfile.dashboard`):** The dashboard `api.ts` defaults `baseUrl` to `""` (same-origin `/api/v1/...`), so the Nginx container requires a reverse-proxy config (or build-time `VITE_API_BASE_URL` + API CORS middleware) to talk to `api:8000` in Compose.
7. **Auth & RBAC hardening (`api/auth/security.py`):** Trusting client-supplied `X-Role` headers and returning `settings.API_KEY` from `/auth/login` is strictly for local development and must be replaced before any shared or pilot deployment.
