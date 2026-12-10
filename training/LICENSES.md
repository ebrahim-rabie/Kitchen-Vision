# License & Provenance Register

This register tracks **code**, **pretrained weights**, **datasets**, and **inference runtimes** separately as required by Stage 3 (Phase 1) of `docs/IMPLEMENTATION_PLAN.md` and `docs/Kitchen_Vision_Plan.md`.

> **Gate rule:** Do not train or deploy commercial production models with any component marked `Pending` or `Conditional` until legal/client sign-off is recorded below.

## 1. Candidate Detector Frameworks & Weights

| Component | Kind | License | Commercial Terms / Notes | Status |
|---|---|---|---|---|
| **MMDetection** (`open-mmlab/mmdetection`) | Code + checkpoints | Apache-2.0 (verify per-checkpoint model card) | Permissive commercial use; verify each specific backbone/checkpoint license individually. | Candidate (Primary Apache-2.0) |
| **torchvision / RT-DETR (Apache-2.0 impls)** | Code + weights | BSD-3-Clause / Apache-2.0 | Permissive commercial use; verify pretrained weight provenance. | Candidate (Fallback) |
| **Ultralytics YOLO11** | Code + weights | AGPL-3.0 or Ultralytics Enterprise | Requires AGPL-3.0 source disclosure or paid Enterprise license for proprietary commercial deployment. | Conditional — Requires Client License Decision |
| **ByteTrack** | Tracker algorithm | MIT | Permissive commercial use (verify re-implementation repo license). | Candidate |

## 2. Candidate Inference Runtimes

| Runtime | License | Notes | Status |
|---|---|---|---|
| **PyTorch** | BSD-3-Clause | Training and offline evaluation default. | Approved for dev/eval |
| **ONNX Runtime** | MIT | Recommended production CPU/GPU inference runtime. | Candidate (Primary) |
| **TensorRT** | Proprietary NVIDIA SLA | Optional; use only if profiled throughput requires it and target host SLA is approved. | Deferred |

## 3. Datasets & Warm-Start Provenance

| Dataset | Role | License / Terms | Restrictions / Notes | Status |
|---|---|---|---|---|
| **Authorized Client Kitchen Footage** | Primary train/val/test truth | Private client authorization | Requires signed authorization reference, retention window, and staff notice. Never commit to Git. | Pending Client Footage |
| **SH17** (industrial PPE) | Optional PPE warm-start | Verify published dataset license before download | Industrial domain; warm-start only, never acceptance proof. | Pending Legal Review |
| **COCO** | Optional utensil warm-start (`cup`) | CC-BY-4.0 (annotations) + Flickr terms (images) | Verify exact checkpoint classes; do not assume `plate` coverage. | Pending Legal Review |
| **Open Images** | Optional utensil warm-start (`plate`/`cup`) | CC-BY-4.0 (annotations) / CC-BY-2.0 (images) | Verify per-image attribution requirements if redistributed. | Pending Legal Review |

## 4. Sign-Off Record

| Field | Value |
|---|---|
| Approved detector stack & license | _Pending client sign-off_ |
| Approved inference runtime | _Pending client sign-off_ |
| Approved warm-start datasets | _Pending client sign-off_ |
| Approved by (name & role) | |
| Date | |
