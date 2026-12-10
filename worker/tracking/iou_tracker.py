from dataclasses import dataclass

from worker.pipeline.frame_types import BBox


def bbox_iou(a: BBox, b: BBox) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    denom = area_a + area_b - inter
    return inter / denom if denom > 0.0 else 0.0


def bbox_area(bbox: BBox) -> float:
    return max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1])


@dataclass(frozen=True)
class DetectionInput:
    class_name: str
    bbox: BBox
    confidence: float


@dataclass(frozen=True)
class TrackedDetection:
    track_id: str
    class_name: str
    bbox: BBox
    confidence: float
    hits: int


@dataclass
class _Track:
    track_id: str
    class_name: str
    bbox: BBox
    confidence: float
    hits: int = 1
    missed: int = 0


class IoUTracker:
    """Two-stage ByteTrack-style per-camera IoU tracker.

    Track IDs are ephemeral and strictly scoped to a single camera session.
    """

    def __init__(
        self,
        prefix: str = "trk",
        high_thresh: float = 0.5,
        low_thresh: float = 0.2,
        iou_thresh: float = 0.3,
        max_age: int = 15,
    ) -> None:
        self.prefix = prefix
        self.high_thresh = high_thresh
        self.low_thresh = low_thresh
        self.iou_thresh = iou_thresh
        self.max_age = max_age
        self._tracks_by_camera: dict[str, dict[str, _Track]] = {}
        self._seq_by_camera: dict[str, int] = {}

    def _next_id(self, camera_id: str) -> str:
        seq = self._seq_by_camera.get(camera_id, 0) + 1
        self._seq_by_camera[camera_id] = seq
        return f"{self.prefix}-{camera_id}-{seq}"

    def _match(
        self,
        tracks: list[_Track],
        detections: list[DetectionInput],
    ) -> tuple[list[tuple[_Track, DetectionInput]], list[_Track], list[DetectionInput]]:
        candidates: list[tuple[float, int, int]] = []
        for t_idx, trk in enumerate(tracks):
            for d_idx, det in enumerate(detections):
                if trk.class_name != det.class_name:
                    continue
                iou = bbox_iou(trk.bbox, det.bbox)
                if iou >= self.iou_thresh:
                    candidates.append((iou, t_idx, d_idx))
        candidates.sort(key=lambda item: item[0], reverse=True)

        used_t: set[int] = set()
        used_d: set[int] = set()
        matched: list[tuple[_Track, DetectionInput]] = []
        for _, t_idx, d_idx in candidates:
            if t_idx in used_t or d_idx in used_d:
                continue
            used_t.add(t_idx)
            used_d.add(d_idx)
            matched.append((tracks[t_idx], detections[d_idx]))

        unmatched_t = [t for i, t in enumerate(tracks) if i not in used_t]
        unmatched_d = [d for i, d in enumerate(detections) if i not in used_d]
        return matched, unmatched_t, unmatched_d

    def update(self, camera_id: str, detections: list[DetectionInput]) -> list[TrackedDetection]:
        cam_tracks = self._tracks_by_camera.setdefault(camera_id, {})
        active_list = list(cam_tracks.values())

        high_dets = [d for d in detections if d.confidence >= self.high_thresh]
        low_dets = [d for d in detections if self.low_thresh <= d.confidence < self.high_thresh]

        matched_hi, unmatched_tracks, unmatched_hi = self._match(active_list, high_dets)
        matched_lo, still_unmatched, _ = self._match(unmatched_tracks, low_dets)

        outputs: list[TrackedDetection] = []
        for trk, det in matched_hi + matched_lo:
            trk.bbox = det.bbox
            trk.confidence = det.confidence
            trk.hits += 1
            trk.missed = 0
            outputs.append(
                TrackedDetection(
                    track_id=trk.track_id,
                    class_name=trk.class_name,
                    bbox=trk.bbox,
                    confidence=trk.confidence,
                    hits=trk.hits,
                )
            )

        for det in unmatched_hi:
            tid = self._next_id(camera_id)
            trk = _Track(
                track_id=tid,
                class_name=det.class_name,
                bbox=det.bbox,
                confidence=det.confidence,
            )
            cam_tracks[tid] = trk
            outputs.append(
                TrackedDetection(
                    track_id=tid,
                    class_name=det.class_name,
                    bbox=det.bbox,
                    confidence=det.confidence,
                    hits=1,
                )
            )

        for trk in still_unmatched:
            trk.missed += 1
            if trk.missed > self.max_age:
                cam_tracks.pop(trk.track_id, None)

        return outputs

    def reset_camera(self, camera_id: str) -> None:
        self._tracks_by_camera.pop(camera_id, None)
