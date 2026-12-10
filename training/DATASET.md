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

## Prepare real data

```powershell
py -m training.prepare_dataset `
  --input data/annotations/manifest.csv `
  --output data/dataset `
  --dataset-version dataset-v1 `
  --authorization "authorized-client-footage-2026-01" `
  --label-guide-version label-guide-v1
```

This writes `data/dataset/manifest.csv` with deterministic `train`/`val`/`test` splits and `data/dataset/splits.json` with checksums and provenance.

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
