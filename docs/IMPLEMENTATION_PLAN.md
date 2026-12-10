# Kitchen Vision — Full Implementation Plan

**Document Version:** 1.0  
**Baseline Codebase:** `v0.1.0` (Offline MVP Skeleton)  
**Companion Specifications:** `docs/SRS.md`, `docs/SDS.md`, `docs/Kitchen_Vision_Plan.md`, `docs/DECISIONS.md`  

---

## 1. Purpose and Starting Baseline

This plan translates `docs/SRS.md` and `docs/SDS.md` into an actionable, stage-by-stage engineering execution roadmap from the current repository (`v0.1.0`) to production operation.

### What Already Exists (`v0.1.0`)
- Deterministic synthetic replay worker (`worker/main.py`, `worker/replay.py`, `worker/ingest/replay.py`).
- Temporal PPE state machine (`worker/logic/ppe_state_machine.py`), `LineCounter`, `ZoneCounter`, SHA-256 idempotency keys, and `HealthMonitor`.
- FastAPI backend (`api/`) with SQLAlchemy 2.0 models (11 tables), Alembic initial migration, API-key + header-role auth, idempotent ingest, event review/audit, CSV exports, and schedule CRUD.
- React + TypeScript + Vite dashboard skeleton (`dashboard/`).
- Synthetic training/evaluation smoke pipeline (`training/`) with `StatisticalPPEModel`.
- Docker Compose skeleton (`deployment/`) and unit/integration tests (`tests/`).

### Key Principle: Gate-Driven Execution
Stages **1 and 2** require **no client camera footage** and can be completed immediately to make the software platform production-shaped. Stages **3 through 6** are gated by real authorized kitchen footage, numeric camera feasibility sign-off, commercial license approval, and shadow-mode soak evidence.

---

## 2. Master Roadmap Overview

```mermaid
flowchart LR
  S1["Stage 1: MVP Hardening & Contracts"] --> S2["Stage 2: Auth, Evidence & Full Dashboard"]
  S1 --> S3["Stage 3: Camera Audit, Licenses & Pilot Dataset"]
  S3 --> S4["Stage 4: Real CV Models, Tracking & Offline Eval"]
  S2 --> S5["Stage 5: Live RTSP Workers & Shadow Pilot"]
  S4 --> S5
  S5 --> S6["Stage 6: Limited Production, Reporting & MLOps"]
```

| Stage | Name | Maps to Canonical Phases | Typical Duration* | Blocked on Client Footage? |
|---|---|---|---:|---|
| **Stage 1** | MVP Hardening, Config & CI | Phase 6 (hardening) | 1 week | No |
| **Stage 2** | Real Auth/RBAC, Evidence Storage & Full Dashboard | Phase 6 (complete) | 2–3 weeks | No |
| **Stage 3** | Camera Feasibility Audit, Licenses & Pilot Dataset | Phases 0–2 | 2–3 weeks | **Yes** |
| **Stage 4** | Real CV Models, Tracking & Video Regression | Phases 3–5 | 3–4 weeks | **Yes** |
| **Stage 5** | Live RTSP Workers, GPU Scheduler & Shadow Pilot | Phase 7 | 2–3 weeks | **Yes** |
| **Stage 6** | Limited Production, Scheduled Reports & MLOps | Phases 8–9 | 2–3 weeks | **Yes** |

*\*Planning ranges assume an active engineering team and timely client sign-offs; they are not accuracy guarantees.*

---

## 3. Stage 1 — MVP Hardening, Config Wiring & CI (Immediate / No Footage Needed)

**Goal:** Resolve all known MVP technical debt in `docs/SDS.md` Section 8, align API/worker contracts, make Docker Compose work end-to-end out of the box, and enforce CI quality gates.

### Work Items

1. **Fix API & Persistence Contract Gaps (`api/`)**
   - `api/services/store.py`:
     - Serialize `payload.filters` via `json.dumps(payload.filters)` in `create_schedule` (remove hardcoded `"{}"`).
     - Update `patch_schedule` to support updating `recurrence`, `timezone`, `filters`, and `enabled`.
     - Make count bucket aggregation interval configurable (default **15 minutes** per SRS Section 6.3, configurable via `COUNT_BUCKET_MINUTES`).
     - Add `list_sites`, `create_camera`, `update_camera`, and `create_camera_config` / `get_active_camera_config`.
   - `api/schemas.py`:
     - Decide and align `"unclear"` handling: either allow `"unclear"` in `ComplianceEventIn.status` (matching `seed_demo_data` and dashboard overview) or emit separate unclear-rate telemetry; document the decision in `docs/DECISIONS.md`.
     - Add `SiteOut`, `CameraIn`, `CameraPatch`, `CameraConfigIn`, `CameraConfigOut`, and `CameraHealthIn` schemas.
   - `api/routes/`:
     - Add `api/routes/sites.py` (`GET /api/v1/sites`).
     - Extend `api/routes/cameras.py` with `POST /api/v1/cameras`, `PATCH /api/v1/cameras/{camera_id}`, and `GET/POST /api/v1/cameras/{camera_id}/configs` (admin-gated).
     - Add `POST /api/v1/ingest/camera-health` in `api/routes/ingest.py` so workers can persist camera health transitions.
     - Wire real bucket grouping/filtering into `GET /api/v1/counts/series` (`api/routes/counts.py`).
     - Add structured error handlers and `X-Request-ID` middleware (`api/app.py`) propagating request IDs into `audit_log`.
   - `api/db/migrations/`:
     - Replace `Base.metadata.create_all` shortcut in new migrations with explicit Alembic table/index DDL migrations and add composite indexes `(camera_id, occurred_at DESC)` on `compliance_events`, `count_events`, and `camera_health_events`.

2. **Config-Driven Worker & Zone Counter Integration (`worker/`)**
   - Add `worker/config.py` to parse `configs/cameras.example.yaml` and `configs/rules.example.yaml` (using `PyYAML` + Pydantic validation) or fetch active `camera_configs` from the API.
   - Update `worker/replay.py` so `ReplayEngine` instantiates `LineCounter`, `ZoneCounter` (entry or occupancy), or disabled counting per class from config, plus per-item PPE `min_pixels`, `grace_seconds`, and `cooldown_seconds`.
   - Update `worker/publisher/http.py` to publish camera health transitions alongside compliance/count events.
   - Add a `--video <path>` CLI option to `worker/main.py` to run `VideoFrameSource` on local MP4/MKV clips.

3. **Fix Docker Compose End-to-End Runtime (`deployment/`)**
   - Add `deployment/nginx.conf` to reverse-proxy `/api/` and `/health/` from the `dashboard` Nginx container to `http://api:8000` (eliminating same-origin failures in Compose).
   - Update `deployment/Dockerfile.dashboard` to copy `deployment/nginx.conf`.
   - Update `deployment/docker-compose.yml` so `worker` passes `--api-url http://api:8000` and waits for `api` readiness (`healthcheck` on `/health/ready`).
   - Add optional CORS middleware configuration to `api/app.py` via `CORS_ORIGINS` env var for decoupled frontend/API development.

4. **CI Pipeline & Test Coverage**
   - Add `.github/workflows/ci.yml` running:
     - `pytest --cov=worker.logic --cov-fail-under=80`
     - `ruff check .`
     - `mypy api worker tests training`
     - `alembic upgrade head` against a clean SQLite/PostgreSQL database
     - `cd dashboard && npm ci && npm run build`
     - Docker Compose build validation.

### Stage 1 Exit Gate
- `pytest`, `ruff`, `mypy`, and `dashboard` build all pass cleanly.
- `docker compose -f deployment/docker-compose.yml --env-file deployment/.env.example up --build` starts all 4 containers cleanly; worker publishes events to `api`, and `http://localhost:5173` loads live data from `api` through Nginx with no errors.
- Logic module coverage >= 80%.

---

## 4. Stage 2 — Security (Auth/RBAC), Evidence Storage & Full Dashboard UX

**Goal:** Upgrade the platform from a local demo skeleton to a secure, reviewer-ready application capable of handling real kitchen snapshots and multi-user workflows.

### Work Items

1. **Authentication, RBAC & Security Hardening (`api/auth/`)**
   - Replace shared `API_KEY` + trusted `X-Role` header with real identity management:
     - **Option A (preferred if client has IdP):** OIDC JWT validation (`JWKS`, issuer/audience check, role claims mapping).
     - **Option B (standalone):** Local `users` table (Alembic migration) with `argon2-cffi` password hashing, short-lived signed JWT access tokens (`15 min`), optional refresh tokens, and TOTP MFA for `admin` accounts.
   - Add dedicated **service identities** (scoped API tokens stored hashed in DB) for worker ingest and report scheduler calls—removing human/service credential overlap.
   - Add rate limiting on authenticated and login endpoints, CSRF protection if cookies are used, and audit logging for all admin mutations and evidence accesses.

2. **Private Evidence Capture, Storage & Retention (`worker/publisher/evidence.py`, `api/services/evidence.py`)**
   - Implement a storage backend interface (`EvidenceStore` protocol) supporting encrypted local filesystem volume (MVP/on-prem) and S3-compatible private object storage (e.g., MinIO/S3).
   - In `worker/`: maintain a small per-camera ring buffer of recent frames so on PPE violation emission, up to 3 frames (**pre / on / post**, JPEG, long edge <= 1280 px, SHA-256 checksummed) are stored under opaque UUID keys and attached to the ingested `ComplianceEvent`.
   - In `api/routes/events.py`: implement authorized binary delivery (`GET /api/v1/evidence/content/{opaque_key}` with short-lived HMAC-signed token <= 5 minutes or direct authorized stream) and log every view to `audit_log`.
   - Add a retention cleanup job (`api/jobs/retention.py`) that deletes expired evidence objects and clears expired keys according to `sites.retention_days` (default 30 days).

3. **Full Operational Web Dashboard (`dashboard/src/`)**
   - **Auth UX:** Login screen / OIDC redirect and role-aware navigation (hide admin tabs from viewers).
   - **Overview:** Live camera health summary cards, processing lag indicators, today's violation/unclear counts, and stale-data warning banner per camera.
   - **Events & Review Workflow:**
     - Filter bar (site, camera, item, status, review state, date/time range) + pagination controls.
     - Event detail drawer displaying model/config versions, confidence, authorized pre/on/post evidence frames, and reviewer disposition form (`POST /api/v1/events/{id}/review`).
   - **Counts:** Interactive time-series chart per camera/class displaying explicit counting mode (`line_crossing`, `zone_entry`, `zone_occupancy`), uncertain counts, and CSV export button.
   - **Camera Setup:** Camera list + create/edit modal, health history timeline, safe reference frame preview, and interactive SVG/Canvas line & polygon ROI editor saving versioned `camera_configs`.
   - **Reports & Admin:** Direct filtered CSV download buttons, Report Schedule CRUD UI, and Admin/Audit log viewer.

### Stage 2 Exit Gate
- Security tests verify unauthorized access returns 401, cross-role privilege escalation returns 403, expired evidence links fail, and secrets are redacted from all logs.
- A reviewer can log into the dashboard, filter events from a local video replay, inspect evidence snapshots, submit a disposition, export filtered CSVs, and verify the audit trail.

---

## 5. Stage 3 — Camera Feasibility Audit, Licensing & Pilot Dataset (Phases 0–2)

**Goal:** Validate real kitchen cameras mathematically before spending effort on labeling/training, lock commercial licenses, and construct a clean, leakage-free pilot dataset.

### Work Items

1. **Client Sign-Offs & Numeric Camera Feasibility Gate (Phase 0)**
   - Inventory pilot site & 1–2 fixed cameras (resolution, FPS, codec, RTSP/TCP profile, lighting shifts).
   - Capture 10–15 minute sample clips across day/night/busy/backlit shifts.
   - Measure and record every metric in `docs/SRS.md` Section 3.2 (person height >= 200 px, head >= 40x40 px, hands >= 25x25 px, Laplacian sharpness >= 100, blur < 1%).
   - Narrow scope or reposition any camera failing visibility gates before labeling.
   - Sign off on `docs/DECISIONS.md` and `docs/Kitchen_Vision_Plan.md` Appendix B:
     - Per-station required PPE items, grace/cooldown timers.
     - Per-camera utensil counting mode, direction, and `plate_stack` policy.
     - Acceptance matrix targets and target compute hardware (GPU model / RAM).

2. **Commercial License & Technology Lock (Phase 1)**
   - Audit licenses separately for **code**, **pretrained weights**, **datasets**, and **inference runtime**:
     - Compare Apache-2.0 stack (e.g., MMDetection / RT-DETR / torchvision / ONNX Runtime) vs. Ultralytics YOLO11 (AGPL-3.0 / Enterprise license).
     - Record license, attribution, and allowed-use terms for any warm-start datasets (`SH17`, `COCO`, `Open Images`).
   - Document chosen primary + fallback options and rejection reasons in `docs/DECISIONS.md`.

3. **Pilot Dataset Creation & Quality Control (Phase 2)**
   - Collect 6–10 hours of authorized footage per pilot camera into private, access-controlled storage (never in Git).
   - Extract frames with motion-based deduplication -> 1,500–3,000 annotated images (>= 200 instances per PPE item/state; >= 100 utensil instances per class/size band).
   - Annotate in CVAT or Label Studio strictly following `training/LABEL_GUIDE.md` (person boxes, head/hand visibility tags, `present`/`absent`/`not_assessable`, utensil boxes, and operational crossing/zone ground truth on 20–30 held-out 2–5 minute clips).
   - Double-label 10% of the pilot set; enforce IAA **Cohen's kappa >= 0.75** (or Krippendorff alpha >= 0.80); adjudicate and refine `LABEL_GUIDE.md`.
   - Run clip/session-level splitting (holding out recording sessions/shifts/cameras) via `training/prepare_dataset.py` and **freeze the test split** with SHA-256 manifests in `training/DATASET.md`.

### Stage 3 Exit Gate
- Signed acceptance matrix, camera inventory, and license register.
- Frozen train/val/test manifests and held-out clip hashes stored in `training/DATASET.md`.
- IAA threshold met and annotation ambiguity resolved.

---

## 6. Stage 4 — Real CV Models, Tracking & Offline Clip Evaluation (Phases 3–5)

**Goal:** Replace mock/statistical placeholders with evaluated kitchen-specific PPE and utensil models + trackers behind the existing worker adapters, and prove clip-level event/count quality offline.

### Work Items

1. **Baseline Benchmarking (Phase 3)**
   - Build a repeatable offline clip runner outputting timestamped JSON predictions and annotated MP4 review videos for visual failure analysis.
   - Run pretrained warm-start candidates (e.g., SH17-initialized PPE baseline; COCO/Open Images utensil baseline) on validation clips.
   - Measure per-class precision/recall/coverage/unclear rate and inference latency on target hardware; record baseline rows and failure gallery in `training/RESULTS.md`.

2. **Separate Task Model Development (Phase 4)**
   - **`training/ppe/` (Model A — Worker/PPE):**
     - Train/fine-tune person + head/hand body-region detector and PPE region classifier (`present`, `absent`, `not_assessable`) using realistic kitchen augmentations (brightness/contrast, mild blur, scale, occlusion—verifying augmentations never erase PPE cues).
     - Handle rare violation imbalance via class weighting/oversampling on training data only.
   - **`training/utensils/` (Model B — Utensils):**
     - Train/fine-tune detector for `cup`, `plate`, and (if signed) `plate_stack`.
   - **Validation Threshold Calibration:** Tune per-class confidence thresholds exclusively on validation clips based on the client's missed-violation vs. false-alert cost. Store thresholds separately from weights.
   - **Artifact Packaging:** Export ONNX/PyTorch weights + class map + preprocessing spec + thresholds + SHA-256 checksum + license notice + model card; register in `model_releases`.

3. **Real Worker Adapters & Per-Camera Tracking (Phase 5)**
   - Implement `worker/tracking/person_tracker.py` and `worker/tracking/utensil_tracker.py` using ByteTrack (per-camera state only; never cross-camera).
   - Implement `worker/models/person_ppe_adapter.py` (detector + person-to-head/hand containment/IoU matcher + region classifier; ambiguous associations route to `not_assessable`) conforming to `PersonPPEModel`.
   - Implement `worker/models/utensil_adapter.py` conforming to `UtensilModel`.
   - Add track-center smoothing and short ID-loss re-association tolerance in `LineCounter` and `ZoneCounter`.

4. **End-to-End Video Regression Evaluation (`tests/video_regression/`)**
   - Replay all 20–30 frozen held-out clips end-to-end through `VideoFrameSource` -> real adapters -> trackers -> `PPEStateMachine` & counters -> API/DB.
   - Report per-camera and per-item results in `training/RESULTS.md`: precision, recall, coverage, unclear rate, false alerts/hour, event delay, counting APE/MAE, duplicate count rate, and failure gallery.

### Stage 4 Exit Gate
- Candidate models beat baseline and meet the signed offline acceptance matrix (or client signs off on narrowed scope/documented limitations).
- Model release manifest, checksums, license notices, and failure gallery are complete.

---

## 7. Stage 5 — Live RTSP Worker Hardening & Shadow Pilot (Phase 7)

**Goal:** Connect live kitchen RTSP cameras with production reliability, isolate failures, validate GPU throughput, and prove accuracy in non-alerting shadow mode over a live soak test.

### Work Items

1. **Per-Camera RTSP Ingestion & Reconnect (`worker/ingest/`)**
   - Implement `worker/ingest/rtsp_reader.py` and `worker/ingest/reconnect.py`:
     - Resolve RTSP URLs from environment/secret manager via `rtsp_secret_ref`; redact credentials in all logs/exceptions.
     - Use FFmpeg-backed RTSP/TCP decoding with per-camera isolated processes/threads.
     - Exponential backoff reconnect loop; record reconnect attempts and emit health transitions (`online` / `degraded` / `offline`) to `/api/v1/ingest/camera-health`.

2. **Bounded Queues & Shared GPU Inference Scheduler (`worker/pipeline/scheduler.py`)**
   - Implement bounded latest-frame queues per camera; drop stale frames immediately when inference lags (recording `stale_frames_dropped`).
   - Implement shared GPU batch scheduler with configurable independent FPS sampling per task (`ppe_fps`, `utensil_fps`).
   - Handle GPU OOM gracefully via batch-size backoff or isolated worker restart while keeping health status visibly `degraded`.
   - Add bounded local retry buffer for transient API/DB outages so memory never grows unboundedly.

3. **Metrics & Live Observability**
   - Expose worker & API Prometheus/JSON metrics: decode FPS, inference FPS, queue depth, stale-frame drops, p50/p95 inference latency, end-to-end event delay, GPU utilization/VRAM, reconnect counts, DB write errors, and storage usage.
   - Configure operator alerting rules for camera offline, stale timestamps, inference degradation, and storage thresholds.

4. **Shadow Deployment, Fault Injection & 24-Hour Soak Test**
   - Deploy to 1–2 pilot cameras with `model_releases.status = "shadow"` (predictions stored for reviewers; no operational alerts or external notifications).
   - Execute resilience drills: unplug/block RTSP stream, pause DB/API, corrupt frame injection, bad model checksum, worker kill/restart.
   - Run continuous 24-hour soak test on target hardware verifying >= 99% uptime, p95 reconnect <= 30 s, p95 event delay <= 5 s, and flat memory/VRAM profile.
   - Collect reviewer feedback on sampled live events, recalibrate thresholds on a calibration split, and re-verify on the frozen test set.

### Stage 5 Exit Gate
- 24-hour soak test and all resilience drills pass with documented evidence.
- Live shadow precision/recall/coverage/false-alert/counting metrics meet signed criteria.
- Per-camera readiness matrix and rollback procedure are verified.

---

## 8. Stage 6 — Limited Production, Scheduled Reporting & MLOps (Phases 8–9)

**Goal:** Go live on shadow-approved cameras/items with automated reporting, backups, retention enforcement, and a controlled continuous-improvement loop.

### Work Items

1. **Scheduled Email Reports & Exports (`api/jobs/scheduler.py`)**
   - Implement APScheduler runner (single-instance MVP; switchable to Celery/Redis or PostgreSQL-backed durable queue if horizontally scaled).
   - Support per-schedule timezone conversion (with explicit DST fold handling), bounded query ranges, duplicate-send idempotency guard, retries with backoff, and audit logging.
   - Add SMTP/email provider integration resolving `recipient_ref` from secrets.
   - Add PDF export generation once report templates are approved.
   - Add WhatsApp integration **only** if contractually required and provider templates are approved.

2. **Production Operations, Backups & Compliance**
   - Configure TLS termination (reverse proxy / load balancer) and secret rotation procedures.
   - Automate daily encrypted PostgreSQL dumps and evidence-store backups (30-day retention) plus a documented monthly restore drill.
   - Verify automated 30-day evidence expiry deletion and data-subject deletion workflow.
   - Finalize `docs/RUNBOOK.md` covering RTSP secret rotation, ROI updates, camera disabling, incident escalation, backup restore, and model rollback.

3. **Continuous Monitoring, Feedback Loop & Safe Retraining (Phase 9)**
   - Track operational & CV drift dashboards: unclear rate, reviewer correction rate, event frequency shifts, and count discrepancies per camera/shift.
   - Establish periodic human review triage: promote confirmed hard examples into a new versioned dataset manifest **only after human approval** (never auto-retrain on raw predictions).
   - Gate every new model version through frozen regression suite -> shadow canary -> promotion -> keep prior immutable release ready for instant rollback.

### Stage 6 Exit Gate
- Client signs final acceptance report, known-limitations register, and support handover (`docs/Kitchen_Vision_Plan.md` Section 18).
- Backup restore, evidence expiry, and model rollback have all been dry-run and verified.

---

## 9. Recommended Immediate Execution Order (Next 2 Weeks)

To maximize momentum while waiting on real kitchen footage and client sign-offs:

1. **Sprint 1 (Stage 1 — Days 1–5):**
   - Fix `store.py` schedule filter serialization, configurable 15-min count bucketing, and `"unclear"` schema alignment.
   - Add Sites/Cameras/CameraConfigs/CameraHealth API endpoints + Alembic composite indexes.
   - Wire YAML config loading + `ZoneCounter` + `--video` flag in `worker/`.
   - Add `deployment/nginx.conf` + fix `Dockerfile.worker` API URL so Docker Compose works cleanly end-to-end.
   - Set up GitHub Actions CI (`pytest`, `ruff`, `mypy`, `alembic`, `npm run build`).
2. **Sprint 2 (Stage 2 — Days 6–12):**
   - Implement private evidence storage + 3-frame violation capture + signed short-lived access.
   - Replace demo API-key/header-role auth with real JWT/OIDC + Argon2 + service identities.
   - Build out dashboard filters, event evidence review drawer, count charts, and ROI line/polygon editor.
3. **Parallel Client Track (Stage 3 kickoff):**
   - Collect sample camera clips, execute the Numeric Camera Feasibility Gate, and sign `docs/DECISIONS.md` (especially commercial detector licensing and acceptance targets).

---

## 10. Verification Commands (Baseline & Every PR)

```powershell
# Backend & worker tests + coverage
py -m pytest -q

# Lint & static type checks
py -m ruff check .
py -m mypy api worker tests training

# Database migration check
py -m alembic upgrade head

# Dashboard typecheck & production bundle
cd dashboard; npm run build

# End-to-end local synthetic smoke
py -m worker.main --duration 30 --fps 5 --output data/events.jsonl

# Full container stack check
docker compose -f deployment/docker-compose.yml --env-file deployment/.env.example up --build
```
