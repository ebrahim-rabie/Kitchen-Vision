# Dataset Manifest

No private footage, RTSP credentials, snapshots, model weights, or generated model artifacts are committed to Git. Use authorized kitchen footage only.

## Annotation CSV

Each row is one labeled PPE region crop. Paths are resolved relative to the manifest file.

| Column | Allowed values |
|---|---|
| `clip_id` | Stable clip identifier; all frames from one clip stay in the same split |
| `frame_id` | Stable frame identifier within the clip |
| `image_path` | Path to the crop image |
| `item` | `hair_cover`, `gloves`, `mask` |
| `state` | `present`, `absent`, `not_assessable`, `not_applicable` |
| `visibility` | `visible`, `partly_visible`, `occluded`, `too_small` |
| `bbox_x1`, `bbox_y1`, `bbox_x2`, `bbox_y2` | Crop coordinates; `x2 > x1`, `y2 > y1` |

See `training/LABEL_GUIDE.md` for labeling rules.

## Stage 3 end-to-end data readiness pipeline (real footage)

1. **Camera feasibility audit (Phase 0):**

```powershell
py -m training.camera_audit --video data/footage/cam01_shift1.mp4 --camera-id cam-pilot-01 --md-out data/audits/cam01.md
```

2. **Extract & deduplicate candidate frames (Phase 2):**

```powershell
py -m training.extract_frames --video data/footage/cam01_shift1.mp4 --camera-id cam-pilot-01 --output data/extracted --fps 1.0 --min-diff 0.03
```

3. **Import CVAT XML or Label Studio JSON exports:**

```powershell
py -m training.import_annotations --input data/exports/label_studio.json --format label_studio --output data/annotations/manifest.csv
```

4. **Measure Inter-Annotator Agreement on the 10% double-labeled subset (`kappa >= 0.75` or `alpha >= 0.80`):**

```powershell
py -m training.iaa --annotator-a data/annotations/double_a.csv --annotator-b data/annotations/double_b.csv
```

5. **Prepare deterministic clip-level splits & validate dataset readiness:**

```powershell
py -m training.prepare_dataset `
  --input data/annotations/manifest.csv `
  --output data/dataset `
  --dataset-version dataset-v1 `
  --authorization "authorized-client-footage-2026-01" `
  --label-guide-version label-guide-v1
py -m training.validate_dataset --manifest data/dataset/manifest.csv --strict-volume
```

This writes `data/dataset/manifest.csv` with deterministic `train`/`val`/`test` splits and `data/dataset/splits.json` with checksums and provenance. See `training/LICENSES.md` and `docs/SIGN_OFF_CHECKLIST.md` for Phase 0–2 gates.

## Synthetic smoke dataset

```powershell
py -m training.make_sample_dataset --output data/sample_dataset
py -m training.prepare_dataset --input data/sample_dataset/manifest.csv --output data/dataset --authorization synthetic-smoke-only
py -m training.train --manifest data/dataset/manifest.csv --version hist-ppe-v1 --output data/models/hist-ppe-v1
py -m training.evaluate_model --model data/models/hist-ppe-v1 --manifest data/dataset/manifest.csv --split test
```

Synthetic results are framework checks only and are not accuracy evidence.

## Dataset sign-off template

| Field | Value |
|---|---|
| Dataset version | |
| Source authorization | |
| Cameras | |
| Recording sessions | |
| Time range | |
| Frame extraction rate | |
| Deduplication method | |
| Label guide version | |
| Classes | |
| PPE states | |
| Visibility tags | |
| Train/validation/test split | |
| Held-out clip IDs and checksums | |
| Inter-annotator agreement | |
| License / attribution | |
| Retention period | |
| Approved by | |
