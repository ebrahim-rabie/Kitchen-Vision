# Stage 3 — Client Kickoff & Sign-Off Checklist (Phases 0–2)

Complete and sign this checklist before committing to production model accuracy targets or large-scale labeling.

## 1. Camera Inventory & Numeric Feasibility Gate (Phase 0)

Run `py -m training.camera_audit --video <clip.mp4> --camera-id <id> --md-out <report.md>` on representative day/night/busy/backlit clips for each candidate camera.

| Camera ID | Location / Station | Resolution (>=1280x720) | FPS (>=15) | Sharpness (>=100) | Blur Rate (<1%) | Region Sizes Verified | Gate Verdict |
|---|---|---:|---:|---:|---:|---|---|
| `cam-pilot-01` | | | | | | | Pending |

## 2. Per-Station PPE & Utensil Policy Sign-Off

| Field | Decision |
|---|---|
| Mandatory PPE items per station (`hair_cover`, `gloves`, `mask`) | |
| Grace period & cooldown seconds per item | |
| Utensil counting mode per camera (`line_crossing` / `zone_entry` / `zone_occupancy` / `disabled`) | |
| Crossing direction & `plate_stack` handling policy | |
| Count bucket timezone & DST fold rule (default 15-min UTC storage) | |
| Target inference hardware (CPU/GPU model, VRAM, max simultaneous cameras) | |

## 3. Acceptance Matrix Sign-Off (Held-Out Clips)

| Metric | Proposed Target | Signed Target |
|---|---:|---:|
| PPE precision (assessable) | >= 0.90 | |
| PPE recall (adjudicated violations) | >= 0.80 | |
| PPE coverage | >= 0.70 | |
| Unclear rate | <= 0.20 | |
| False alerts / camera-hour | <= 2.0 | |
| Live event delay (p95) | <= 5 s | |
| Counting APE (`true >= 10`) | <= 10% | |
| Count MAE per bucket | <= 1 item | |
| Duplicate count rate | <= 1% | |
| 24h stream uptime / p95 reconnect | >= 99% / <= 30 s | |

## 4. Legal, Privacy & License Sign-Off (Phase 1)

- [ ] Written authorization obtained to process footage from all pilot cameras.
- [ ] Staff privacy notice and retention policy (default 30 days) confirmed.
- [ ] Commercial license choice locked in `training/LICENSES.md` and `docs/DECISIONS.md`.
- [ ] Confirmed non-goals: no face recognition, no worker ID tracking, no automated staff discipline.

## 5. Pilot Dataset Quality Gate (Phase 2)

- [ ] 6–10 hours footage extracted & deduplicated via `training/extract_frames.py`.
- [ ] Labeled in CVAT / Label Studio and imported via `training/import_annotations.py`.
- [ ] 10% double-labeled subset passes `training/iaa.py` (`kappa >= 0.75` or `alpha >= 0.80`).
- [ ] Clip-level train/val/test split frozen via `training/prepare_dataset.py` and passes `training/validate_dataset.py --strict-volume`.

| Role | Name | Signature / Approval | Date |
|---|---|---|---|
| Client Sponsor | | | |
| Technical Lead | | | |
| Privacy / Legal Reviewer | | | |
