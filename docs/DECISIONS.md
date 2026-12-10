# Decision Log

This file records the decisions implemented in the offline MVP skeleton. It is a starting point for client sign-off in Phase 1 of `Kitchen_Vision_Plan.md`.

| ID | Decision | Chosen option | Fallback | Status |
|---|---|---|---|---|
| D-01 | API framework | FastAPI | None for MVP | Implemented |
| D-02 | Database | SQLite locally, PostgreSQL in Compose | None | Implemented |
| D-03 | Migrations | Alembic | `create_all` for local demo | Implemented |
| D-04 | Detector framework | Framework-neutral adapter with mock models | YOLO11 or MMDetection after benchmark | Deferred |
| D-05 | Tracking | Adapter boundary; mock track IDs | ByteTrack after benchmark | Deferred |
| D-06 | Inference runtime | Mock adapters | PyTorch then ONNX Runtime | Deferred |
| D-07 | PPE logic | Region classifier contract with `present`, `absent`, `not_assessable` | Direct PPE detector | Implemented as contract |
| D-08 | Counting | Per-camera line/zone mode | Disable unsupported cameras | Line and zone implemented |
| D-09 | Auth | API key + role header | OIDC | Implemented for local demo |
| D-10 | Evidence | Opaque key stub | Private object storage | Stubbed |
| D-11 | Reports | CSV + schedule CRUD | PDF/WhatsApp later | Partially implemented |
| D-12 | Packaging | Docker Compose | None | Implemented |

## Client decisions still required

- Camera IDs, RTSP profiles, and numeric visibility thresholds.
- PPE item policy and grace/cooldown values per camera.
- Counting mode, direction, stack semantics, and bucket timezone rules.
- License approval for code, weights, datasets, and runtime.
- Acceptance clips, metrics, reviewers, and retention periods.
