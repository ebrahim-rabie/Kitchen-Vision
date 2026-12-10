# Software Requirements Specification (SRS)
## Kitchen Vision System

**Document Version:** 1.0  
**Status:** Active — Aligned with `docs/Kitchen_Vision_Plan.md` and current repository implementation (`v0.1.0`)  
**Standard Basis:** ISO/IEC/IEEE 29148 / IEEE 830  

---

## 1. Introduction

### 1.1 Purpose
This Software Requirements Specification (SRS) defines the functional, interface, data, quality, security, and operational requirements for the **Kitchen Vision System**. It covers both the **full target production system** (as defined in `docs/Kitchen_Vision_Plan.md`) and the **current offline MVP implementation status**, explicitly distinguishing what is implemented today versus what is intentionally deferred.

### 1.2 Implementation Status Legend
Every requirement in this specification is tagged with its current repository implementation status:

| Tag | Meaning |
|---|---|
| **Implemented (MVP)** | Built and verified in the current repository (`v0.1.0`) using local/synthetic workflows. |
| **Partial (MVP)** | Contract, skeleton, or local-only implementation exists; production hardening or full feature scope remains. |
| **Deferred (Target)** | Specified for target pilot/production releases (Phases 7–9); not yet implemented in code. |

### 1.3 Product Scope
Kitchen Vision is an **assistive computer-vision monitoring platform** for commercial kitchens. Using existing fixed camera streams (RTSP in production; synthetic/file replay in offline MVP), the system:
1. Detects and temporarily tracks kitchen workers to assess required Personal Protective Equipment (**PPE**: hair cover, gloves, mask).
2. Detects, tracks, and counts utensils (**cup**, **plate**, and optionally **plate_stack**) according to signed per-camera geometric rules (line crossing, zone entry, or zone occupancy).
3. Persists versioned, idempotent compliance events, count buckets, camera health transitions, and human review dispositions.
4. Exposes an authenticated REST API, a role-aware web dashboard, CSV exports, and scheduled reporting.
5. Provides a reproducible, auditable ML dataset preparation, training, evaluation, and release workflow.

### 1.4 Intended Audience
- **Engineering & ML Teams:** Implementation, architecture, testing, and model lifecycle execution.
- **Client Stakeholders & Operations:** Scope sign-off, camera feasibility approval, metric acceptance, and privacy governance.
- **QA & Reviewers:** Verification of requirements, acceptance testing, and human-in-the-loop review workflows.

### 1.5 Definitions, Acronyms, and Abbreviations
- **PPE:** Personal Protective Equipment (`hair_cover`, `gloves`, `mask`; `beard` / `beard_cover` deferred).
- **RTSP:** Real-Time Streaming Protocol used to ingest IP camera video feeds.
- **Track ID:** An ephemeral, per-camera, per-session technical identifier for an observed person or utensil. Never mapped to employee identity.
- **Abstention (`unclear` / `not_assessable`):** A first-class output emitted when visual evidence is insufficient, occluded, blurry, low-resolution, or conflicting.
- **Shadow Mode:** Live RTSP inference where predictions are persisted for reviewer inspection without triggering operational alerts.
- **APE / MAE:** Absolute Percentage Error / Mean Absolute Error (utensil counting accuracy metrics).
- **IAA:** Inter-Annotator Agreement (Cohen's kappa or Krippendorff's alpha).

### 1.6 References
- `docs/Kitchen_Vision_Plan.md` — Canonical system, CV lifecycle, acceptance matrix, and phase plan.
- `docs/DECISIONS.md` — Architecture and technology decision log.
- `docs/RUNBOOK.md` — Local and operational runbook.
- `training/DATASET.md` & `training/LABEL_GUIDE.md` — Dataset governance and annotation standards.
- `docs/SDS.md` — Companion Software Design Specification.

---

## 2. Overall Description

### 2.1 Product Perspective
Kitchen Vision operates as a self-contained, on-premise or private-cloud modular system composed of:
- **Camera / Replay Workers (`worker/`):** Frame ingestion, model inference via framework-neutral adapters, temporal PPE state machine, line/zone utensil counting, health tracking, and idempotent event publishing.
- **Backend API & Persistence (`api/`):** FastAPI service, SQLAlchemy/Alembic persistence (SQLite for local dev, PostgreSQL for Docker/production), authentication/RBAC, CSV exports, evidence delivery, and report scheduling.
- **Web Dashboard (`dashboard/`):** React + TypeScript + Vite single-page application for operational monitoring, event inspection, and reporting.
- **Training & Evaluation Toolkit (`training/`):** Offline dataset validation/splitting, baseline training, evaluation, and results tracking.

### 2.2 User Classes and Roles

| Role | Description & Permissions | Status |
|---|---|---|
| **Viewer** | Read-only access to permitted dashboards, camera health, compliance events, counts, and CSV exports. | Partial (MVP) |
| **Reviewer** | All Viewer permissions, plus ability to inspect event evidence and submit review dispositions (`correct`, `incorrect`, `unclear`) with reasons recorded in audit history. | Partial (MVP) |
| **Administrator** | All Reviewer permissions, plus management of sites, cameras, counting geometry/rules, thresholds, users, and report schedules. | Partial (MVP) |
| **Service Identity** | Non-human credentials used by camera workers and report schedulers for event ingestion and automated jobs. | Deferred (Target) |

*MVP note:* Authentication currently uses a shared `X-API-Key` / Bearer token paired with an `X-Role` header (`viewer`, `reviewer`, `admin`). Full OIDC/Argon2 identity management and distinct service identities are deferred.

### 2.3 Operating Environment
- **Backend & Worker Runtime:** Python >= 3.11 (Docker images use `python:3.12-slim`), FastAPI, Uvicorn, SQLAlchemy 2.0, Alembic, OpenCV (headless), NumPy, HTTPX.
- **Database:** SQLite (local development) and PostgreSQL 16 (Docker Compose / production).
- **Frontend Runtime:** Node 22 build toolchain, React 18, TypeScript 5, Vite 5, served via Nginx in container deployment.
- **Container Packaging:** Docker Compose (`deployment/docker-compose.yml`).
- **Target Inference Hardware:** Optional NVIDIA GPU runtime for live multi-camera PyTorch/ONNX Runtime inference (CPU-only offline replay supported in MVP).

### 2.4 Design and Implementation Constraints
- **No third-party cloud AI inference:** Kitchen video frames and evidence snapshots must not be transmitted to external third-party AI APIs.
- **Framework-neutral model boundary:** Business logic, API schemas, and UI must not couple directly to vendor-specific detector outputs (e.g., Ultralytics or MMDetection objects).
- **Licensing compliance:** Code, pretrained weights, datasets, and inference runtimes must be independently vetted for commercial licensing compatibility (e.g., AGPL-3.0 vs. Apache-2.0) before production deployment.
- **Secrets hygiene:** Raw video footage, model weights, snapshots, and RTSP credentials must never be committed to Git.

### 2.5 Explicit Non-Goals (First Release)
The system **shall not**:
1. Perform facial recognition, employee identity recognition, biometric matching, or attendance tracking.
2. Perform cross-camera person re-identification.
3. Trigger automated disciplinary action or unsupervised staff enforcement.
4. Claim PPE compliance or violations when the target body region is occluded, out of view, or below minimum pixel thresholds.
5. Claim exact item counts for arbitrary overlapping stacks of dishes from a single camera angle.
6. Act as a general-purpose continuous video archive or multi-tenant SaaS billing platform.

### 2.6 Assumptions and Dependencies
- Authorized kitchen footage across representative shifts and lighting conditions will be supplied before real model training or accuracy sign-off.
- Candidate cameras must pass the Numeric Camera Feasibility Gate (Section 3.2) prior to committing to accuracy targets.
- Client stakeholders must sign off on per-camera PPE policies, grace/cooldown durations, counting modes, stack policies, retention periods, and the acceptance matrix (see `docs/DECISIONS.md`).

---

## 3. External Interface Requirements

### 3.1 User Interfaces (Web Dashboard)

| Screen | Required Capabilities | Status |
|---|---|---|
| **Global Health Banner** | Display API readiness status and a prominent degraded/stale banner whenever camera or inference health is not current. Missing data must never appear as zero violations. | Implemented (MVP) |
| **Overview** | Show active camera count, PPE violation totals, unclear event totals, counted utensils, and processing lag. | Partial (MVP — lag & live camera health trends deferred) |
| **Events** | Filterable event list (site, camera, item, status, date range), event detail view (model/config versions, confidence), authorized evidence preview, and reviewer disposition form. | Partial (MVP — table view implemented; filters, evidence preview, and review UI deferred) |
| **Counts** | Per-camera utensil count buckets and time series displaying explicit counting semantics (`line_crossing`, `zone_entry`, `zone_occupancy`) and export links. | Partial (MVP — bucket table implemented; charts and filters deferred) |
| **Cameras / Setup** | List cameras with active state, resolution, FPS, stream health, safe preview, and interactive line/polygon configuration editor. | Partial (MVP — table view implemented; live health & geometry editor deferred) |
| **Reports** | Trigger filtered CSV exports (PDF later) and manage scheduled email report configurations. | Partial (MVP — endpoint references displayed; interactive export/schedule UI deferred) |
| **Admin / Audit** | Manage user access, view rule/model version history, and inspect reviewer audit logs. | Deferred (Target) |

### 3.2 Hardware and Camera Interfaces (Feasibility Gate)
To qualify for live monitoring, each camera stream must satisfy the following starting feasibility thresholds (or have scope explicitly narrowed):

| Parameter | Target Threshold |
|---|---|
| Resolution | >= 1280 x 720 px |
| Frame Rate | >= 15 fps |
| Video Codec / Transport | H.264 over RTSP/TCP preferred |
| Person Bounding Box Height | >= 200 px |
| Head / Face Region | >= 40 x 40 px (default area gate >= 1200 px²) |
| Hand Region | >= 25 x 25 px (default area gate >= 625 px²) |
| PPE Region | >= 30 x 30 px |
| Focus / Sharpness | Laplacian variance >= 100 |
| Motion Blur Rejection | < 1% of sampled frames |
| Lighting Coverage | Validated separately for day/night/IR and backlighting |

### 3.3 Software and API Interfaces
The backend exposes a versioned JSON/CSV REST API under `/api/v1` plus unversioned health probes (`/health/live`, `/health/ready`).

| Endpoint | Method | Role / Auth | Purpose | Status |
|---|---|---|---|---|
| `/health/live` | `GET` | Public | Process liveness probe | Implemented (MVP) |
| `/health/ready` | `GET` | Public | Database connectivity readiness probe | Implemented (MVP) |
| `/api/v1/auth/login` | `POST` | Auth | Credential login / token issuance | Partial (MVP — returns API key stub) |
| `/api/v1/sites` | `GET` | Viewer+ | List configured sites | Deferred (Target) |
| `/api/v1/cameras` | `GET` | Viewer+ | List cameras with `site_id` / `status` filters | Implemented (MVP) |
| `/api/v1/cameras` | `POST` | Admin | Register camera and secret reference | Deferred (Target) |
| `/api/v1/cameras/{camera_id}` | `PATCH` | Admin | Update camera metadata / active flag | Deferred (Target) |
| `/api/v1/cameras/{camera_id}/health` | `GET` | Viewer+ | Recent camera health transitions | Implemented (MVP) |
| `/api/v1/events` | `GET` | Viewer+ | Paginated, filtered compliance events | Implemented (MVP) |
| `/api/v1/events/{event_id}` | `GET` | Viewer+ | Retrieve single compliance event | Implemented (MVP) |
| `/api/v1/events/{event_id}/review` | `POST` | Reviewer+ | Record human review disposition & audit log | Implemented (MVP) |
| `/api/v1/evidence/{opaque_key}` | `GET` | Viewer+ | Authorize and return short-lived evidence reference | Partial (MVP — metadata stub; binary storage deferred) |
| `/api/v1/counts/summary` | `GET` | Viewer+ | Aggregated utensil count buckets | Implemented (MVP) |
| `/api/v1/counts/series` | `GET` | Viewer+ | Time-series utensil counts | Partial (MVP — aliases summary; dynamic bucketing deferred) |
| `/api/v1/exports/events.csv` | `GET` | Viewer+ | Export filtered compliance events as CSV | Implemented (MVP) |
| `/api/v1/exports/counts.csv` | `GET` | Viewer+ | Export filtered count buckets as CSV | Implemented (MVP) |
| `/api/v1/report-schedules` | `GET` | Viewer+ | List report schedules | Implemented (MVP) |
| `/api/v1/report-schedules` | `POST` | Admin | Create a report schedule | Implemented (MVP) |
| `/api/v1/report-schedules/{id}` | `PATCH` | Admin | Enable/disable or update schedule | Partial (MVP — `enabled` toggle only) |
| `/api/v1/ingest/compliance-events` | `POST` | Service / Auth | Idempotent batch ingestion of compliance events | Implemented (MVP) |
| `/api/v1/ingest/count-events` | `POST` | Service / Auth | Idempotent batch ingestion of count events + bucket update | Implemented (MVP) |

### 3.4 Communications and Notification Interfaces
- **Worker-to-API:** HTTP/HTTPS JSON batch ingestion (`X-API-Key` header) with explicit error reporting on unreachable API; optional local JSONL sink (`--no-api`). **Implemented (MVP)**.
- **Email Reporting:** Scheduled email dispatch via SMTP/provider for filtered summaries with timezone handling and duplicate-send protection. **Deferred (Target)**.
- **WhatsApp Reporting:** Deferred until contractual approval, provider onboarding, and pre-approved message templates exist. **Deferred (Target)**.

---

## 4. Functional Requirements

### 4.1 Site, Camera, and Rule Configuration
- **FR-01 — Site and Camera Management** (`Partial (MVP)`): The system shall represent sites (with timezone and retention policy) and cameras (with active state, resolution, FPS, sampling profile, and RTSP secret reference rather than plaintext credentials). *MVP:* DB models, seed data, read API, and `configs/cameras.example.yaml` exist; write APIs are deferred.
- **FR-02 — Versioned Per-Camera Rules** (`Partial (MVP)`): The system shall support versioned per-camera configurations specifying required PPE items, visibility/pixel thresholds, grace/cooldown timers, counting modes, line/polygon geometry, and effective timestamps. *MVP:* `camera_configs` table and `configs/rules.example.yaml` exist; dynamic rule loading in the worker and config CRUD APIs are deferred.

### 4.2 Video Ingestion and Camera Health
- **FR-03 — Frame Acquisition and Replay** (`Partial (MVP)`): The worker shall support deterministic offline replay (synthetic frames and local video files via OpenCV) and live RTSP stream decoding with automatic reconnect backoff, bounded latest-frame queues, and stale-frame dropping. *MVP:* `SyntheticFrameSource` and `VideoFrameSource` implemented; RTSP reader, reconnect loop, and bounded GPU queue scheduler deferred.
- **FR-04 — Camera and Worker Health Monitoring** (`Partial (MVP)`): The system shall track per-camera health states (`online`, `degraded`, `offline`), last frame timestamps, reconnect counts, and stale-frame drops, transitioning a camera to `offline` after a configurable timeout and persisting health transitions. *MVP:* Worker `HealthMonitor` and API `GET /cameras/{id}/health` implemented; worker-to-API health publishing and live lag metrics deferred.

### 4.3 Worker Detection and Temporal PPE Compliance
- **FR-05 — Person, Region, and PPE Perception** (`Partial (MVP)`): The worker shall detect people, localize relevant body regions (`head`, `hands`), classify visibility (`visible`, `partly_visible`, `occluded`, `too_small`), and output per-item PPE predictions (`present`, `absent`, `not_assessable`, `not_applicable`) with confidence scores via a framework-neutral `PersonPPEModel` interface. Track IDs must be temporary and camera-local. *MVP:* Protocol, `MockPersonPPEModel`, and `StatisticalRegionClassifier` implemented; real detector/tracker weights deferred.
- **FR-06 — Temporal PPE State Machine & Abstention** (`Implemented (MVP)`): For each `(camera_id, track_id, item)`, the system shall evaluate observations using wall-clock timestamps (not raw frame counts) through states `UNKNOWN -> OBSERVING -> COMPLIANT / SUSPECTED -> COOLDOWN` and `UNCLEAR`:
  - Observations failing region visibility, minimum pixel area, assessable state, or minimum confidence (`min_confidence`, default `0.6`) shall transition to `UNCLEAR` and never emit a violation.
  - Sustained `present` evidence for `min_evidence_seconds` (default `2.0s`) shall emit a `compliant` event once per transition.
  - Sustained `absent` evidence for `grace_seconds` (default `3.0s`) shall emit a single `violation` event and enter `COOLDOWN` for `cooldown_seconds` (default `30.0s`) to suppress duplicate alerts.
  - Tracks stale beyond `max_stale_seconds` (default `5.0s`) shall expire to `UNCLEAR` (preserving active cooldowns).

### 4.4 Utensil Detection and Counting
- **FR-07 — Utensil Detection and Explicit Counting Modes** (`Partial (MVP)`): The worker shall detect and track utensils (`cup`, `plate`, and optionally `plate_stack`) via a `UtensilModel` interface and count them according to each camera's configured semantic mode:
  1. **Line Crossing (`Implemented (MVP)`):** Require a track center to stabilize on one side of a configured line (outside `margin_px`) for `stability_seconds`, then stabilize on the opposite side, counting once only in the configured direction (`positive`, `negative`, or `both`).
  2. **Zone Entry (`Implemented (MVP)`):** Require a track center to be outside a configured polygon, then dwell inside for `dwell_seconds`, counting once per track.
  3. **Zone Occupancy (`Implemented (MVP)`):** Emit periodic bucketed occupancy snapshots representing visible tracked count at sample time (not cumulative throughput).
  *MVP note:* `LineCounter` and `ZoneCounter` are implemented and unit-tested; `ReplayEngine` currently wires `LineCounter` by default and uses `MockUtensilModel`.

### 4.5 Event Persistence and Idempotent Ingestion
- **FR-08 — Idempotent Event Publishing and Storage** (`Implemented (MVP)`): Every emitted compliance and count event shall carry `model_version`, `config_version`, UTC `occurred_at`, and a deterministic SHA-256 `idempotency_key`. Re-submitting identical events via `/api/v1/ingest/*` shall deduplicate cleanly and return `{accepted, duplicates}` without creating duplicate records or double-incrementing `count_buckets`.
- **FR-09 — Event and Count Querying** (`Implemented (MVP)`): The API shall support filtering compliance events by `site_id`, `camera_id`, `item`, `status`, and `from`/`to` time range with pagination (`page`, `page_size`), and querying aggregated `count_buckets` by `site_id`, `camera_id`, `class`, and time range.

### 4.6 Human Review and Evidence Management
- **FR-10 — Reviewer Disposition and Audit Trail** (`Implemented (MVP)`): Authorized `reviewer` or `admin` users shall be able to review any compliance event via `POST /api/v1/events/{event_id}/review`, updating `review_state` to `reviewed`, appending an immutable `review_feedback` row (`reviewer`, `disposition`, `reason`, timestamp), and recording an `audit_log` entry.
- **FR-11 — Controlled Evidence Access** (`Partial (MVP)`): Violation episodes shall capture up to three frames (pre/on/post, JPEG <= 1280 px long edge, encrypted at rest, checksummed) stored privately and referenced by opaque keys—never public URLs. Requests to `/api/v1/evidence/{opaque_key}` shall authorize the caller and return short-lived access (<= 5 minutes). *MVP:* Endpoint returns opaque-key metadata with configured TTL (`300s`); actual frame capture, encryption, object storage, and binary streaming are deferred.

### 4.7 Exports and Scheduled Reporting
- **FR-12 — Data Exports** (`Partial (MVP)`): Authorized users shall be able to export filtered compliance events (`/api/v1/exports/events.csv`) and count buckets (`/api/v1/exports/counts.csv`) as CSV matching dashboard query filters. PDF exports are deferred until report templates are approved.
- **FR-13 — Report Schedules** (`Partial (MVP)`): Administrators shall be able to list, create, and enable/disable scheduled report definitions (`owner`, `channel`, `recipient_ref`, `timezone`, `recurrence`, `filters`, `enabled`). *MVP:* CRUD endpoints and database table implemented; `filters` persistence on create currently defaults to `"{}"` and the background execution scheduler (`api/jobs/scheduler.py`) is a stub.

### 4.8 ML Training and Model Governance
- **FR-14 — Reproducible Dataset and Model Pipeline** (`Partial (MVP)`): The system shall support dataset validation, authorization tracking, session/clip-level deterministic train/val/test splitting (no random adjacent-frame splits), model training with checksummed artifacts and metadata manifests, held-out evaluation reporting per-class metrics (precision, recall, coverage, unclear rate, latency), and appending results to `training/RESULTS.md`. *MVP:* Implemented for the baseline `StatisticalPPEModel` region classifier with synthetic smoke-test tooling; deep-learning detector/tracker training and model registry promotion workflows are deferred.

---

## 5. Non-Functional Requirements

### 5.1 Model Quality and Operational Acceptance Matrix (Target Pilot Defaults)
Evaluated per camera and per item on frozen held-out clips split by session/time/camera (subject to Phase 0 client sign-off):

| Metric | Formula / Definition | Target | Gate Action if Missed |
|---|---|---:|---|
| **PPE Precision** | `TP / (TP + FP)` on assessable decisions | >= 0.90 | Reduce item/camera scope |
| **PPE Recall** | `TP / (TP + FN)` on adjudicated violation windows | >= 0.80 | Add violation training data |
| **PPE Coverage** | Assessable worker-seconds / visible worker-seconds | >= 0.70 | Rework camera or narrow task |
| **Unclear Rate** | Unclear decisions / all decisions | <= 0.20 | Review visibility / thresholds |
| **False Alerts** | Judged-wrong violations / camera-hour | <= 2 | Tune grace / cooldown |
| **Event Delay (p95)** | Event emission time − source frame time | <= 5 s (live) | Optimize sampling / inference |
| **Counting APE** | `|pred - true| / true` (for `true >= 10`) | <= 10% | Disable counting on camera |
| **Count MAE** | Mean `|pred - true|` per time bucket | <= 1 item | Change mode or disable |
| **Duplicate Count Rate** | Duplicate counts / total counts | <= 1% | Tune tracker / hysteresis |
| **Stream Uptime** | Connected time / scheduled time (24 h soak) | >= 99% | Fix infrastructure / RTSP |
| **Reconnect Time (p95)** | Disconnect to first valid frame | <= 30 s | Tune RTSP reconnect backoff |

*Reporting rule:* Precision must never be reported without coverage, recall, unclear rate, and false alerts/hour.

### 5.2 Performance and Scalability
- **NFR-01 — Bounded Backpressure** (`Deferred (Target)`): Live frame queues shall be bounded; when inference falls behind, stale frames must be dropped rather than allowing unbounded memory or latency growth.
- **NFR-02 — Configurable Sampling Rates** (`Partial (MVP)`): PPE and utensil pipelines shall support independent configurable FPS sampling per camera (e.g., 5 FPS PPE, 10 FPS utensils).
- **NFR-03 — Pagination & Query Bounds** (`Implemented (MVP)`): Event list queries shall enforce bounded page sizes (`1..500`, default `50`) and index-backed time ordering.

### 5.3 Reliability and Fault Isolation
- **NFR-04 — Per-Camera Failure Isolation** (`Deferred (Target)`): A disconnect, corrupt frame, or decode error on one camera shall not interrupt processing on other cameras.
- **NFR-05 — Fail-Closed Visibility** (`Partial (MVP)`): Model load failures, GPU OOMs, or API/DB outages shall surface explicit degraded/unhealthy status and must never silently report zero violations.
- **NFR-06 — Idempotent Retries** (`Implemented (MVP)`): Worker retries against ingestion endpoints shall not corrupt counts or duplicate compliance events.
- **NFR-07 — Rollback Readiness** (`Deferred (Target)`): Model releases shall be immutable and checksummed so production can roll back to a prior model/config pair without retraining.

### 5.4 Security Requirements
- **NFR-08 — Authentication & Authorization** (`Partial (MVP)`): All `/api/v1/*` endpoints shall require authentication and enforce role checks (`viewer`, `reviewer`, `admin`). Production target: OIDC (or Argon2 local passwords), MFA for admins, 15-minute access tokens, and distinct service identities.
- **NFR-09 — Credential & Secret Protection** (`Partial (MVP)`): RTSP URLs/passwords, API keys, JWT secrets, and recipient tokens shall be injected via environment variables or a secret manager and redacted from logs.
- **NFR-10 — Transport & Web Hardening** (`Deferred (Target)`): Production deployments shall enforce TLS in transit, CSRF protection for cookie-based sessions, rate limiting, and output escaping.
- **NFR-11 — Auditability** (`Partial (MVP)`): Human review actions and administrative mutations shall be logged to `audit_log` with actor, action, target, request ID, and UTC timestamp.

### 5.5 Privacy and Responsible AI Requirements
- **NFR-12 — No Persistent Worker Identity** (`Implemented (MVP)`): Track IDs shall remain ephemeral within a single camera session; no biometric embeddings or employee identifiers shall be stored.
- **NFR-13 — Minimal Evidence Capture & Retention** (`Deferred (Target)`): No snapshots for compliant events by default; violation snapshots retained for 30 days by default with automated expiry deletion and support for deletion requests.
- **NFR-14 — Human-Gated Retraining** (`Deferred (Target)`): Reviewer feedback shall inform future datasets only after explicit human verification and dataset version approval—never via unsupervised auto-retraining.

### 5.6 Maintainability and Code Quality
- **NFR-15 — Automated Verification** (`Implemented (MVP)`): Repository changes shall pass `pytest`, `ruff`, and `mypy` checks, with Alembic migration validation and >= 80% target coverage on core logic modules.

---

## 6. Data Requirements

### 6.1 Domain Vocabularies
- **Body Region Visibility:** `visible`, `partly_visible`, `occluded`, `too_small`
- **Model PPE Prediction State:** `present`, `absent`, `not_assessable`, `not_applicable`
- **Persisted Compliance Status:** `compliant`, `violation`, `unclear`
- **Review State:** `pending`, `reviewed`
- **Counting Mode:** `line_crossing`, `zone_entry`, `zone_occupancy`
- **Camera Health State:** `online`, `degraded`, `offline`

### 6.2 Core Persistent Entities
Defined in `api/db/models.py` and mirrored in `docs/Kitchen_Vision_Plan.md`:
`sites`, `cameras`, `camera_configs`, `model_releases`, `compliance_events`, `count_events`, `count_buckets`, `camera_health_events`, `review_feedback`, `report_schedules`, and `audit_log`.

### 6.3 Timezone and Bucketing Rules
- All persisted timestamps shall be stored in **UTC** (`DateTime(timezone=True)`).
- Operational count buckets default to **15-minute intervals** in production (MVP ingest currently buckets at 1-minute resolution via `replace(second=0, microsecond=0)`).
- Reports and UI shall render timestamps in the configured site timezone with explicit DST fold handling (deferred in MVP).

---

## 7. Verification, Release Gates, and Open Decisions

### 7.1 Promotion Gates (Canonical Phases 0–9)
1. **Data Gate (Phases 0–2):** Camera feasibility passed, authorization/retention signed, annotation guide validated (IAA kappa >= 0.75 or Krippendorff alpha >= 0.80), frozen test split created, licenses approved.
2. **Offline Gate (Phases 3–6):** Baseline vs. fine-tuned candidates evaluated on frozen clips; temporal/counting logic and end-to-end offline replay verified.
3. **Shadow Gate (Phase 7):** Live RTSP deployment running without operational alerts; 24-hour soak test passed; thresholds calibrated with reviewers.
4. **Limited Production Gate (Phase 8):** Only shadow-approved cameras/items enabled; rollback artifact verified; backups and retention deletion tested.
5. **Operations & Drift Gate (Phase 9):** Continuous monitoring of uptime, unclear rate, correction rate, and count drift; all updates traceable and reversible.

### 7.2 Open Client Decisions Blocking Live Deployment
Per `docs/DECISIONS.md` and `docs/Kitchen_Vision_Plan.md` Section 19:
- Final camera inventory, RTSP profiles, and signed numeric visibility thresholds.
- Mandatory PPE items and grace/cooldown durations per station.
- Per-camera utensil counting mode, direction, stack policy, and DST/bucket rules.
- Target compute hardware (GPU availability) and simultaneous camera capacity.
- Commercial license approval for detector framework, weights, datasets, and runtime.
- Formal legal/privacy approval, retention windows, acceptance clips, and notification channels (email vs. WhatsApp).
