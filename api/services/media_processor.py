import base64
import re
import tempfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from sqlalchemy.orm import Session

from api.auth.tokens import sign_evidence_token
from api.config import settings
from api.schemas import CameraHealthIn, ComplianceEventIn, CountEventIn
from api.services import evidence as evidence_service
from api.services import store
from worker.logic.count_events import CountEventDraft
from worker.logic.ids import idempotency_key
from worker.logic.line_counter import Line, LineCounter, Point
from worker.logic.ppe_state_machine import (
    ComplianceEventDraft,
    PPEObservation,
    PPEStateMachine,
)
from worker.models.statistical import StatisticalRegionClassifier
from worker.pipeline.frame_types import BBox, BodyRegionObservation, PPEPrediction, Visibility
from worker.publisher.evidence import encode_evidence_jpeg
from worker.tracking.iou_tracker import DetectionInput, IoUTracker, bbox_iou

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
DEFAULT_STAT_MODEL_DIR = Path("data/models/hist-ppe-v1")


@dataclass(frozen=True)
class DetectedPersonSummary:
    track_id: str
    bbox: tuple[int, int, int, int]
    confidence: float
    ppe: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class MediaAnalysisResult:
    media_type: str
    filename: str
    camera_id: str
    width: int
    height: int
    fps: float
    frames_processed: int
    sharpness_median: float
    blur_rate: float
    feasibility_passed: bool
    feasibility_notes: list[str]
    people_detected: int
    utensils_detected: int
    detections_sample: list[dict[str, Any]]
    compliance_events: list[dict[str, Any]]
    count_events: list[dict[str, Any]]
    persisted_compliance: int
    persisted_counts: int
    annotated_evidence_key: str | None
    annotated_preview_url: str | None
    model_version: str
    disclaimer: str
    annotated_video_key: str | None = None
    annotated_video_url: str | None = None


def _safe_download_name(filename: str, suffix: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).stem).strip("._") or "processed"
    return f"annotated_{stem}{suffix}"


class _AnnotatedVideoRecorder:
    """Encodes annotated video frames into an MP4 file on disk and returns bytes."""

    def __init__(
        self,
        width: int,
        height: int,
        fps: float,
        max_long_edge: int = 1280,
    ) -> None:
        long_edge = max(width, height)
        if long_edge > max_long_edge:
            scale = max_long_edge / float(long_edge)
            out_w = max(2, int(width * scale) // 2 * 2)
            out_h = max(2, int(height * scale) // 2 * 2)
        else:
            out_w = max(2, width // 2 * 2)
            out_h = max(2, height // 2 * 2)
        self.size = (out_w, out_h)
        self.frames_written = 0
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
            self.path = Path(tmp.name)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")  # type: ignore[attr-defined]
        self._writer = cv2.VideoWriter(str(self.path), fourcc, max(1.0, fps), self.size)

    def write(self, frame: np.ndarray) -> None:
        if not self._writer.isOpened():
            return
        h, w = frame.shape[:2]
        out = (
            cv2.resize(frame, self.size, interpolation=cv2.INTER_AREA)
            if (w, h) != self.size
            else frame
        )
        self._writer.write(out)
        self.frames_written += 1

    def finalize_bytes(self) -> bytes | None:
        self._writer.release()
        try:
            if self.frames_written == 0 or not self.path.is_file():
                return None
            raw = self.path.read_bytes()
            return raw if raw else None
        finally:
            if self.path.exists():
                self.path.unlink()

    def cleanup(self) -> None:
        self._writer.release()
        if self.path.exists():
            self.path.unlink()


def _create_hog_detector() -> Any:
    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(
        cv2.HOGDescriptor_getDefaultPeopleDetector()  # type: ignore[attr-defined]
    )
    return hog


def _create_face_cascade() -> Any:
    cascade_dir = getattr(cv2, "data", None)
    if cascade_dir is None:
        return None
    xml = Path(cascade_dir.haarcascades) / "haarcascade_frontalface_alt2.xml"
    if not xml.is_file():
        return None
    clf = cv2.CascadeClassifier(str(xml))
    return None if clf.empty() else clf


def _detect_people_combined(hog: Any, face_cascade: Any, image: np.ndarray) -> list[DetectionInput]:
    people = _detect_people_opencv(hog, image)
    if face_cascade is None:
        return people
    h, w = image.shape[:2]
    scale = 1.0
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if max(h, w) > 640:
        scale = 640.0 / float(max(h, w))
        gray = cv2.resize(
            gray,
            (max(32, int(w * scale)), max(32, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    faces = face_cascade.detectMultiScale(
        gray, scaleFactor=1.12, minNeighbors=4, minSize=(28, 28)
    )
    for fx, fy, fw, fh in faces:
        rx1 = fx / scale
        ry1 = fy / scale
        rfw = fw / scale
        rfh = fh / scale
        px1 = max(0.0, rx1 - 0.9 * rfw)
        py1 = max(0.0, ry1 - 0.25 * rfh)
        px2 = min(float(w), rx1 + 1.9 * rfw)
        py2 = min(float(h), ry1 + 3.8 * rfh)
        cand: BBox = (px1, py1, px2, py2)
        if any(bbox_iou(cand, p.bbox) >= 0.35 for p in people):
            continue
        people.append(DetectionInput(class_name="person", bbox=cand, confidence=0.82))
    return people


def _load_optional_classifier() -> tuple[StatisticalRegionClassifier | None, str]:
    if (DEFAULT_STAT_MODEL_DIR / "model.npz").is_file():
        clf = StatisticalRegionClassifier(DEFAULT_STAT_MODEL_DIR)
        return clf, f"opencv-hog+{clf.model.version}"
    return None, "opencv-hog-preview-v1"


def _detect_people_opencv(hog: Any, image: np.ndarray) -> list[DetectionInput]:
    h, w = image.shape[:2]
    scale = 1.0
    resized = image
    if max(h, w) > 512:
        scale = 512.0 / float(max(h, w))
        resized = cv2.resize(
            image,
            (max(64, int(w * scale)), max(128, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    rh, rw = resized.shape[:2]
    if rw < 64 or rh < 128:
        return []
    rects, weights = hog.detectMultiScale(
        resized, winStride=(8, 8), padding=(8, 8), scale=1.1
    )
    results: list[DetectionInput] = []
    if len(rects) == 0:
        return results
    for rect, weight in zip(rects, weights, strict=False):
        score = float(np.atleast_1d(weight)[0])
        if score < 0.35:
            continue
        x, y, bw, bh = [int(v) for v in rect]
        x1 = max(0.0, x / scale)
        y1 = max(0.0, y / scale)
        x2 = min(float(w), (x + bw) / scale)
        y2 = min(float(h), (y + bh) / scale)
        conf = min(0.99, max(0.4, 1.0 / (1.0 + float(np.exp(-score)))))
        results.append(DetectionInput(class_name="person", bbox=(x1, y1, x2, y2), confidence=conf))
    return results


def _detect_utensils_opencv(image: np.ndarray) -> list[DetectionInput]:
    """Lightweight circular-contour candidate detector for cup/plate preview."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (7, 7), 1.5)
    h, w = gray.shape[:2]
    min_r = max(12, min(h, w) // 40)
    max_r = max(min_r + 10, min(h, w) // 6)
    circles = cv2.HoughCircles(
        blurred,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(24, min_r * 2),
        param1=90,
        param2=42,
        minRadius=min_r,
        maxRadius=max_r,
    )
    detections: list[DetectionInput] = []
    if circles is None:
        return detections
    for cx, cy, r in np.round(circles[0, :8]).astype(int):
        x1 = float(max(0, cx - r))
        y1 = float(max(0, cy - r))
        x2 = float(min(w, cx + r))
        y2 = float(min(h, cy + r))
        cls_name = "plate" if (2 * r) >= max(48, min(h, w) // 10) else "cup"
        detections.append(
            DetectionInput(class_name=cls_name, bbox=(x1, y1, x2, y2), confidence=0.65)
        )
    return detections


def _derive_body_regions(person_bbox: BBox) -> tuple[BodyRegionObservation, BodyRegionObservation]:
    x1, y1, x2, y2 = person_bbox
    pw = max(1.0, x2 - x1)
    ph = max(1.0, y2 - y1)

    head_bbox: BBox = (x1 + 0.2 * pw, y1, x2 - 0.2 * pw, y1 + 0.26 * ph)
    head_area = (head_bbox[2] - head_bbox[0]) * (head_bbox[3] - head_bbox[1])
    head_vis: Visibility = "visible" if head_area >= 1200.0 else "too_small"

    hands_bbox: BBox = (x1 + 0.05 * pw, y1 + 0.45 * ph, x2 - 0.05 * pw, y1 + 0.72 * ph)
    hands_area = (hands_bbox[2] - hands_bbox[0]) * (hands_bbox[3] - hands_bbox[1])
    hands_vis: Visibility = "visible" if hands_area >= 625.0 else "too_small"

    return (
        BodyRegionObservation("head", head_bbox, head_vis, head_area),
        BodyRegionObservation("hands", hands_bbox, hands_vis, hands_area),
    )


def _assess_region(
    image: np.ndarray,
    region: BodyRegionObservation,
    item: str,
    classifier: StatisticalRegionClassifier | None,
) -> PPEPrediction:
    if region.visibility in ("occluded", "too_small"):
        return PPEPrediction(state="not_assessable", confidence=0.0, evidence_bbox=region.bbox)
    if classifier is not None:
        return classifier.predict_region(image, region.bbox, item)
    # Without trained kitchen weights, abstain honestly rather than fabricating a violation
    return PPEPrediction(state="not_assessable", confidence=0.45, evidence_bbox=region.bbox)


def _annotate_frame(
    image: np.ndarray,
    people: list[DetectedPersonSummary],
    utensils: list[tuple[str, str, BBox]],
    line_y: int,
    sharpness: float,
    model_version: str,
) -> np.ndarray:
    canvas = image.copy()
    h, w = canvas.shape[:2]
    # Draw counting line
    cv2.line(canvas, (0, line_y), (w, line_y), (34, 197, 94), 2)
    cv2.putText(
        canvas,
        "counting line",
        (10, max(20, line_y - 8)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (34, 197, 94),
        2,
    )

    for person in people:
        x1, y1, x2, y2 = person.bbox
        statuses = [info["state"] for info in person.ppe.values()]
        color = (239, 68, 68) if "absent" in statuses else (245, 158, 11)
        if statuses and all(s == "present" for s in statuses):
            color = (34, 197, 94)
        cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
        summary_txt = " ".join(f"{k}:{v['state']}" for k, v in person.ppe.items())
        cv2.putText(
            canvas,
            f"{person.track_id} | {summary_txt}",
            (x1, max(18, y1 - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            color,
            2,
        )

    for track_id, cls_name, bbox in utensils:
        ux1, uy1, ux2, uy2 = [int(v) for v in bbox]
        cv2.rectangle(canvas, (ux1, uy1), (ux2, uy2), (59, 130, 246), 2)
        cv2.putText(
            canvas,
            f"{cls_name} ({track_id})",
            (ux1, max(18, uy1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (59, 130, 246),
            2,
        )

    header = f"{model_version} | {w}x{h} | sharpness={sharpness:.1f}"
    cv2.rectangle(canvas, (0, 0), (min(w, 560), 28), (15, 23, 42), -1)
    cv2.putText(
        canvas, header, (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (232, 237, 244), 1
    )
    return canvas


def _decode_frames(
    data: bytes,
    filename: str,
    sample_fps: float,
    max_frames: int,
) -> tuple[str, list[tuple[datetime, np.ndarray]], float]:
    ext = Path(filename).suffix.lower()
    start = datetime.now(timezone.utc).replace(microsecond=0)

    if ext in IMAGE_EXTENSIONS:
        arr = np.frombuffer(data, dtype=np.uint8)
        image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("Could not decode uploaded image file")
        return "image", [(start, image)], 0.0

    if ext in VIDEO_EXTENSIONS:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(data)
            tmp_path = Path(tmp.name)
        try:
            cap = cv2.VideoCapture(str(tmp_path))
            if not cap.isOpened():
                raise ValueError("Could not open uploaded video file")
            src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 15.0)
            stride = max(int(round(src_fps / max(sample_fps, 0.5))), 1)
            frames: list[tuple[datetime, np.ndarray]] = []
            idx = 0
            try:
                while len(frames) < max_frames:
                    ok, frame = cap.read()
                    if not ok:
                        break
                    if idx % stride == 0:
                        ts = start + timedelta(seconds=idx / max(src_fps, 1.0))
                        frames.append((ts, frame))
                    idx += 1
            finally:
                cap.release()
            if not frames:
                raise ValueError("Uploaded video contained no readable frames")
            return "video", frames, src_fps
        finally:
            if tmp_path.exists():
                tmp_path.unlink()

    raise ValueError(
        f"Unsupported media file type '{ext}'. "
        f"Supported images: {sorted(IMAGE_EXTENSIONS)}; videos: {sorted(VIDEO_EXTENSIONS)}"
    )


def process_uploaded_media(
    db: Session,
    data: bytes,
    filename: str,
    camera_id: str,
    actor: str,
    sample_fps: float = 2.0,
    max_frames: int = 45,
    persist: bool = True,
) -> MediaAnalysisResult:
    media_type, frames, src_fps = _decode_frames(data, filename, sample_fps, max_frames)
    first_img = frames[0][1]
    height, width = first_img.shape[:2]

    hog = _create_hog_detector()
    face_cascade = _create_face_cascade()
    classifier, model_version = _load_optional_classifier()
    person_tracker = IoUTracker(prefix="person")
    utensil_tracker = IoUTracker(prefix="utensil")
    state_machine = PPEStateMachine(min_evidence_seconds=0.0, grace_seconds=0.5)
    line_y = height // 2
    line_counter = LineCounter(
        line=Line(Point(0.0, float(line_y)), Point(float(width), float(line_y))),
        direction="both",
        stability_seconds=0.0,
        margin_px=5.0,
    )

    sharpness_scores: list[float] = []
    emitted_compliance: list[ComplianceEventDraft] = []
    emitted_counts: list[CountEventDraft] = []
    all_person_ids: set[str] = set()
    all_utensil_ids: set[str] = set()
    best_frame: np.ndarray = first_img
    best_people: list[DetectedPersonSummary] = []
    best_utensils: list[tuple[str, str, BBox]] = []
    best_score = -1
    recorder = (
        _AnnotatedVideoRecorder(width, height, fps=max(1.0, sample_fps))
        if media_type == "video"
        else None
    )

    try:
        for ts, frame_img in frames:
            gray = cv2.cvtColor(frame_img, cv2.COLOR_BGR2GRAY)
            sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            sharpness_scores.append(sharpness)

            tracked_people = person_tracker.update(
                camera_id, _detect_people_combined(hog, face_cascade, frame_img)
            )
            tracked_utensils = utensil_tracker.update(
                camera_id, _detect_utensils_opencv(frame_img)
            )

            frame_people_summaries: list[DetectedPersonSummary] = []
            for person in tracked_people:
                all_person_ids.add(person.track_id)
                head_reg, hands_reg = _derive_body_regions(person.bbox)
                region_map = {"hair_cover": head_reg, "mask": head_reg, "gloves": hands_reg}
                ppe_out: dict[str, dict[str, Any]] = {}
                for item, reg in region_map.items():
                    pred = _assess_region(frame_img, reg, item, classifier)
                    ppe_out[item] = {
                        "state": pred.state,
                        "confidence": round(pred.confidence, 3),
                        "visibility": reg.visibility,
                        "area_pixels": round(reg.area_pixels, 1),
                    }
                    if media_type == "image":
                        status_str = (
                            "compliant"
                            if pred.state == "present"
                            else ("violation" if pred.state == "absent" else "unclear")
                        )
                        if status_str in ("compliant", "violation"):
                            emitted_compliance.append(
                                ComplianceEventDraft(
                                    camera_id=camera_id,
                                    track_id=person.track_id,
                                    item=item,
                                    status=(
                                        "compliant" if status_str == "compliant" else "violation"
                                    ),
                                    occurred_at=ts,
                                    confidence=pred.confidence,
                                    model_version=model_version,
                                    config_version="upload-v1",
                                    idempotency_key=idempotency_key(
                                        camera_id,
                                        person.track_id,
                                        item,
                                        status_str,
                                        ts.isoformat(),
                                        filename,
                                    ),
                                )
                            )
                    else:
                        obs = PPEObservation(
                            item=item,
                            state=pred.state,
                            confidence=pred.confidence,
                            region_visible=reg.visibility in ("visible", "partly_visible"),
                            min_pixel_ok=reg.area_pixels >= (625.0 if item == "gloves" else 1200.0),
                            timestamp=ts,
                        )
                        ev = state_machine.observe(
                            camera_id=camera_id,
                            track_id=person.track_id,
                            observation=obs,
                            model_version=model_version,
                            config_version="upload-v1",
                        )
                        if ev is not None:
                            emitted_compliance.append(ev)

                frame_people_summaries.append(
                    DetectedPersonSummary(
                        track_id=person.track_id,
                        bbox=(
                            int(person.bbox[0]),
                            int(person.bbox[1]),
                            int(person.bbox[2]),
                            int(person.bbox[3]),
                        ),
                        confidence=round(person.confidence, 3),
                        ppe=ppe_out,
                    )
                )

            frame_utensil_vis: list[tuple[str, str, BBox]] = []
            for ut in tracked_utensils:
                all_utensil_ids.add(ut.track_id)
                frame_utensil_vis.append((ut.track_id, ut.class_name, ut.bbox))
                if media_type == "video":
                    c_ev = line_counter.update(
                        camera_id=camera_id,
                        track_id=ut.track_id,
                        class_name=ut.class_name,
                        bbox=ut.bbox,
                        timestamp=ts,
                        confidence=ut.confidence,
                        model_version=model_version,
                        config_version="upload-v1",
                    )
                    if c_ev is not None:
                        emitted_counts.append(c_ev)

            if media_type == "image" and tracked_utensils:
                by_cls: dict[str, int] = {}
                for ut in tracked_utensils:
                    by_cls[ut.class_name] = by_cls.get(ut.class_name, 0) + 1
                for cls_name, cnt in by_cls.items():
                    emitted_counts.append(
                        CountEventDraft(
                            camera_id=camera_id,
                            track_id="snapshot",
                            class_name=cls_name,
                            mode="zone_occupancy",
                            direction="snapshot",
                            occurred_at=ts,
                            confidence=0.65,
                            model_version=model_version,
                            config_version="upload-v1",
                            idempotency_key=idempotency_key(
                                camera_id, cls_name, "zone_occupancy", ts.isoformat(), filename
                            ),
                            count=cnt,
                        )
                    )

            if recorder is not None:
                recorder.write(
                    _annotate_frame(
                        frame_img,
                        frame_people_summaries,
                        frame_utensil_vis,
                        line_y,
                        sharpness,
                        model_version,
                    )
                )

            score = len(frame_people_summaries) * 3 + len(frame_utensil_vis)
            if score > best_score:
                best_score = score
                best_frame = frame_img
                best_people = frame_people_summaries
                best_utensils = frame_utensil_vis
    except Exception:
        if recorder is not None:
            recorder.cleanup()
        raise

    video_key: str | None = None
    video_url: str | None = None
    if recorder is not None:
        mp4_bytes = recorder.finalize_bytes()
        if mp4_bytes:
            vid_obj = evidence_service.save_evidence(
                db,
                camera_id=camera_id,
                data=mp4_bytes,
                content_type="video/mp4",
            )
            vid_signed = sign_evidence_token(
                vid_obj.opaque_key,
                actor,
                min(settings.EVIDENCE_URL_TTL_SECONDS, 300),
                settings.JWT_SECRET,
            )
            dl_name = _safe_download_name(filename, ".mp4")
            video_key = vid_obj.opaque_key
            video_url = (
                f"/api/v1/evidence/content/{vid_obj.opaque_key}"
                f"?token={vid_signed}&download=1&filename={dl_name}"
            )

    sharpness_median = float(np.median(sharpness_scores)) if sharpness_scores else 0.0
    blur_rate = (
        sum(1 for s in sharpness_scores if s < 100.0) / len(sharpness_scores)
        if sharpness_scores
        else 1.0
    )
    notes: list[str] = []
    if width < 1280 or height < 720:
        notes.append(f"Resolution {width}x{height} is below 1280x720 pilot gate")
    if media_type == "video" and src_fps < 15.0:
        notes.append(f"FPS {src_fps:.1f} is below 15.0 pilot gate")
    if sharpness_median < 100.0:
        notes.append(f"Median sharpness {sharpness_median:.1f} is below 100.0 threshold")
    feasibility_passed = len(notes) == 0

    annotated = _annotate_frame(
        best_frame, best_people, best_utensils, line_y, sharpness_median, model_version
    )
    annotated_jpeg = encode_evidence_jpeg(annotated, max_long_edge=1280)
    ev_obj = evidence_service.save_evidence(
        db,
        camera_id=camera_id,
        data=annotated_jpeg,
        content_type="image/jpeg",
    )
    signed = sign_evidence_token(
        ev_obj.opaque_key, actor, min(settings.EVIDENCE_URL_TTL_SECONDS, 300), settings.JWT_SECRET
    )
    preview_url = f"/api/v1/evidence/content/{ev_obj.opaque_key}?token={signed}"

    persisted_compliance = 0
    persisted_counts = 0
    if persist:
        for ev in emitted_compliance:
            _, inserted = store.ingest_compliance_event(
                db,
                ComplianceEventIn(
                    camera_id=ev.camera_id,
                    occurred_at=ev.occurred_at,
                    track_id=ev.track_id,
                    item=ev.item,
                    status=ev.status,
                    confidence=ev.confidence,
                    model_version=ev.model_version,
                    config_version=ev.config_version,
                    idempotency_key=ev.idempotency_key,
                    evidence_key=ev_obj.opaque_key,
                ),
            )
            if inserted:
                persisted_compliance += 1
        for c_ev in emitted_counts:
            _, inserted = store.ingest_count_event(
                db,
                CountEventIn(
                    camera_id=c_ev.camera_id,
                    occurred_at=c_ev.occurred_at,
                    track_id=c_ev.track_id,
                    class_name=c_ev.class_name,
                    mode=c_ev.mode,
                    direction=c_ev.direction,
                    count=c_ev.count,
                    confidence=c_ev.confidence,
                    model_version=c_ev.model_version,
                    config_version=c_ev.config_version,
                    idempotency_key=c_ev.idempotency_key,
                ),
            )
            if inserted:
                persisted_counts += 1
        store.ingest_camera_health(
            db,
            CameraHealthIn(
                camera_id=camera_id,
                state="online" if feasibility_passed else "degraded",
                occurred_at=datetime.now(timezone.utc),
                reason=f"analyzed {media_type}: {filename}",
            ),
        )

    store.log_audit(
        db,
        actor=actor,
        action="analyze_media",
        target=f"{camera_id}:{filename}",
    )

    return MediaAnalysisResult(
        media_type=media_type,
        filename=filename,
        camera_id=camera_id,
        width=width,
        height=height,
        fps=round(src_fps, 2),
        frames_processed=len(frames),
        sharpness_median=round(sharpness_median, 2),
        blur_rate=round(blur_rate, 3),
        feasibility_passed=feasibility_passed,
        feasibility_notes=notes,
        people_detected=len(all_person_ids),
        utensils_detected=len(all_utensil_ids),
        detections_sample=[
            {
                "track_id": p.track_id,
                "bbox": list(p.bbox),
                "confidence": p.confidence,
                "ppe": p.ppe,
            }
            for p in best_people
        ],
        compliance_events=[
            {
                "item": e.item,
                "status": e.status,
                "track_id": e.track_id,
                "confidence": round(e.confidence, 3),
                "occurred_at": e.occurred_at.isoformat(),
            }
            for e in emitted_compliance
        ],
        count_events=[
            {
                "class_name": c.class_name,
                "mode": c.mode,
                "direction": c.direction,
                "count": c.count,
                "occurred_at": c.occurred_at.isoformat(),
            }
            for c in emitted_counts
        ],
        persisted_compliance=persisted_compliance,
        persisted_counts=persisted_counts,
        annotated_evidence_key=ev_obj.opaque_key,
        annotated_preview_url=preview_url,
        annotated_video_key=video_key,
        annotated_video_url=video_url,
        model_version=model_version,
        disclaimer=(
            "Preview pipeline using OpenCV HOG/contour detectors and local baseline classifier "
            "(abstains as not_assessable when no trained kitchen model is present). "
            "Not a production accuracy benchmark."
        ),
    )


def stream_uploaded_media(
    db: Session,
    data: bytes,
    filename: str,
    camera_id: str,
    actor: str,
    sample_fps: float = 4.0,
    max_frames: int = 90,
    persist: bool = True,
) -> Iterator[dict[str, Any]]:
    """Yield live frame-by-frame annotated detection updates, then final summary."""
    ext = Path(filename).suffix.lower()
    if ext not in VIDEO_EXTENSIONS and ext not in IMAGE_EXTENSIONS:
        raise ValueError(
            f"Unsupported media file type '{ext}'. "
            f"Supported images: {sorted(IMAGE_EXTENSIONS)}; videos: {sorted(VIDEO_EXTENSIONS)}"
        )

    hog = _create_hog_detector()
    face_cascade = _create_face_cascade()
    classifier, model_version = _load_optional_classifier()
    person_tracker = IoUTracker(prefix="person")
    utensil_tracker = IoUTracker(prefix="utensil")
    state_machine = PPEStateMachine(min_evidence_seconds=0.0, grace_seconds=0.5)

    start = datetime.now(timezone.utc).replace(microsecond=0)
    tmp_path: Path | None = None
    cap: Any = None
    stream_recorder: _AnnotatedVideoRecorder | None = None
    single_image: np.ndarray | None = None
    src_fps = 0.0
    est_total = 1
    stride = 1
    media_type = "image" if ext in IMAGE_EXTENSIONS else "video"

    try:
        if media_type == "image":
            arr = np.frombuffer(data, dtype=np.uint8)
            single_image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if single_image is None:
                raise ValueError("Could not decode uploaded image file")
            height, width = single_image.shape[:2]
        else:
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
                tmp.write(data)
                tmp_path = Path(tmp.name)
            cap = cv2.VideoCapture(str(tmp_path))
            if not cap.isOpened():
                raise ValueError("Could not open uploaded video file")
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 15.0)
            total_raw = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            stride = max(int(round(src_fps / max(sample_fps, 0.5))), 1)
            est_total = (
                min(max_frames, max(1, (total_raw + stride - 1) // stride))
                if total_raw > 0
                else max_frames
            )

        line_y = height // 2
        line_counter = LineCounter(
            line=Line(Point(0.0, float(line_y)), Point(float(width), float(line_y))),
            direction="both",
            stability_seconds=0.0,
            margin_px=5.0,
        )

        sharpness_scores: list[float] = []
        emitted_compliance: list[ComplianceEventDraft] = []
        emitted_counts: list[CountEventDraft] = []
        running_counts: dict[str, int] = {}
        all_person_ids: set[str] = set()
        all_utensil_ids: set[str] = set()
        best_frame: np.ndarray | None = None
        best_people: list[DetectedPersonSummary] = []
        best_utensils: list[tuple[str, str, BBox]] = []
        best_score = -1
        processed = 0
        raw_idx = 0
        stream_recorder = (
            _AnnotatedVideoRecorder(width, height, fps=max(1.0, sample_fps))
            if media_type == "video"
            else None
        )

        while processed < max_frames:
            if media_type == "image":
                if processed > 0 or single_image is None:
                    break
                frame_img = single_image
                rel_sec = 0.0
            else:
                ok, frame_img = cap.read()
                if not ok:
                    break
                if raw_idx % stride != 0:
                    raw_idx += 1
                    continue
                rel_sec = raw_idx / max(src_fps, 1.0)
                raw_idx += 1

            processed += 1
            ts = start + timedelta(seconds=rel_sec)
            gray = cv2.cvtColor(frame_img, cv2.COLOR_BGR2GRAY)
            sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            sharpness_scores.append(sharpness)

            tracked_people = person_tracker.update(
                camera_id, _detect_people_combined(hog, face_cascade, frame_img)
            )
            tracked_utensils = utensil_tracker.update(
                camera_id, _detect_utensils_opencv(frame_img)
            )

            frame_people: list[DetectedPersonSummary] = []
            new_comp: list[ComplianceEventDraft] = []
            for person in tracked_people:
                all_person_ids.add(person.track_id)
                head_reg, hands_reg = _derive_body_regions(person.bbox)
                region_map = {"hair_cover": head_reg, "mask": head_reg, "gloves": hands_reg}
                ppe_out: dict[str, dict[str, Any]] = {}
                for item, reg in region_map.items():
                    pred = _assess_region(frame_img, reg, item, classifier)
                    ppe_out[item] = {
                        "state": pred.state,
                        "confidence": round(pred.confidence, 3),
                        "visibility": reg.visibility,
                        "area_pixels": round(reg.area_pixels, 1),
                    }
                    obs = PPEObservation(
                        item=item,
                        state=pred.state,
                        confidence=pred.confidence,
                        region_visible=reg.visibility in ("visible", "partly_visible"),
                        min_pixel_ok=reg.area_pixels >= (625.0 if item == "gloves" else 1200.0),
                        timestamp=ts,
                    )
                    ev = state_machine.observe(
                        camera_id=camera_id,
                        track_id=person.track_id,
                        observation=obs,
                        model_version=model_version,
                        config_version="upload-v1",
                    )
                    if ev is not None:
                        emitted_compliance.append(ev)
                        new_comp.append(ev)
                frame_people.append(
                    DetectedPersonSummary(
                        track_id=person.track_id,
                        bbox=(
                            int(person.bbox[0]),
                            int(person.bbox[1]),
                            int(person.bbox[2]),
                            int(person.bbox[3]),
                        ),
                        confidence=round(person.confidence, 3),
                        ppe=ppe_out,
                    )
                )

            frame_utensils: list[tuple[str, str, BBox]] = []
            new_cnt: list[CountEventDraft] = []
            for ut in tracked_utensils:
                all_utensil_ids.add(ut.track_id)
                frame_utensils.append((ut.track_id, ut.class_name, ut.bbox))
                if media_type == "video":
                    c_ev = line_counter.update(
                        camera_id=camera_id,
                        track_id=ut.track_id,
                        class_name=ut.class_name,
                        bbox=ut.bbox,
                        timestamp=ts,
                        confidence=ut.confidence,
                        model_version=model_version,
                        config_version="upload-v1",
                    )
                    if c_ev is not None:
                        emitted_counts.append(c_ev)
                        new_cnt.append(c_ev)
                        running_counts[c_ev.class_name] = (
                            running_counts.get(c_ev.class_name, 0) + c_ev.count
                        )

            annotated = _annotate_frame(
                frame_img, frame_people, frame_utensils, line_y, sharpness, model_version
            )
            count_hud = (
                " | ".join(f"{k}: {v}" for k, v in sorted(running_counts.items()))
                if running_counts
                else "counts: 0"
            )
            cv2.putText(
                annotated,
                f"LIVE f{processed}/{est_total} ({rel_sec:.1f}s) | {count_hud}",
                (8, max(50, height - 14)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (34, 197, 94),
                2,
            )
            if stream_recorder is not None:
                stream_recorder.write(annotated)

            score = len(frame_people) * 3 + len(frame_utensils)
            if best_frame is None or score > best_score:
                best_score = score
                best_frame = frame_img.copy()
                best_people = frame_people
                best_utensils = frame_utensils

            live_jpeg = encode_evidence_jpeg(annotated, max_long_edge=720, quality=75)
            yield {
                "type": "frame",
                "frame_index": processed,
                "total_frames": max(est_total, processed),
                "timestamp_sec": round(rel_sec, 2),
                "sharpness": round(sharpness, 1),
                "people": [
                    {
                        "track_id": p.track_id,
                        "bbox": list(p.bbox),
                        "confidence": p.confidence,
                        "ppe": p.ppe,
                    }
                    for p in frame_people
                ],
                "utensils_in_frame": len(frame_utensils),
                "running_counts": dict(running_counts),
                "new_compliance_events": [
                    {
                        "item": e.item,
                        "status": e.status,
                        "track_id": e.track_id,
                        "confidence": round(e.confidence, 3),
                        "occurred_at": e.occurred_at.isoformat(),
                    }
                    for e in new_comp
                ],
                "new_count_events": [
                    {
                        "class_name": c.class_name,
                        "mode": c.mode,
                        "direction": c.direction,
                        "count": c.count,
                        "occurred_at": c.occurred_at.isoformat(),
                    }
                    for c in new_cnt
                ],
                "image_b64": base64.b64encode(live_jpeg).decode("ascii"),
            }

        if processed == 0 or best_frame is None:
            raise ValueError("Uploaded media contained no readable frames")

        sharpness_median = float(np.median(sharpness_scores)) if sharpness_scores else 0.0
        blur_rate = (
            sum(1 for s in sharpness_scores if s < 100.0) / len(sharpness_scores)
            if sharpness_scores
            else 1.0
        )
        notes: list[str] = []
        if width < 1280 or height < 720:
            notes.append(f"Resolution {width}x{height} is below 1280x720 pilot gate")
        if media_type == "video" and src_fps < 15.0:
            notes.append(f"FPS {src_fps:.1f} is below 15.0 pilot gate")
        if sharpness_median < 100.0:
            notes.append(f"Median sharpness {sharpness_median:.1f} is below 100.0 threshold")
        feasibility_passed = len(notes) == 0

        final_annotated = _annotate_frame(
            best_frame, best_people, best_utensils, line_y, sharpness_median, model_version
        )
        ev_obj = evidence_service.save_evidence(
            db,
            camera_id=camera_id,
            data=encode_evidence_jpeg(final_annotated, max_long_edge=1280),
            content_type="image/jpeg",
        )
        signed = sign_evidence_token(
            ev_obj.opaque_key,
            actor,
            min(settings.EVIDENCE_URL_TTL_SECONDS, 300),
            settings.JWT_SECRET,
        )
        preview_url = f"/api/v1/evidence/content/{ev_obj.opaque_key}?token={signed}"

        stream_video_key: str | None = None
        stream_video_url: str | None = None
        if stream_recorder is not None:
            mp4_bytes = stream_recorder.finalize_bytes()
            if mp4_bytes:
                vid_obj = evidence_service.save_evidence(
                    db,
                    camera_id=camera_id,
                    data=mp4_bytes,
                    content_type="video/mp4",
                )
                vid_signed = sign_evidence_token(
                    vid_obj.opaque_key,
                    actor,
                    min(settings.EVIDENCE_URL_TTL_SECONDS, 300),
                    settings.JWT_SECRET,
                )
                dl_name = _safe_download_name(filename, ".mp4")
                stream_video_key = vid_obj.opaque_key
                stream_video_url = (
                    f"/api/v1/evidence/content/{vid_obj.opaque_key}"
                    f"?token={vid_signed}&download=1&filename={dl_name}"
                )

        persisted_compliance = 0
        persisted_counts = 0
        if persist:
            for ev in emitted_compliance:
                _, inserted = store.ingest_compliance_event(
                    db,
                    ComplianceEventIn(
                        camera_id=ev.camera_id,
                        occurred_at=ev.occurred_at,
                        track_id=ev.track_id,
                        item=ev.item,
                        status=ev.status,
                        confidence=ev.confidence,
                        model_version=ev.model_version,
                        config_version=ev.config_version,
                        idempotency_key=ev.idempotency_key,
                        evidence_key=ev_obj.opaque_key,
                    ),
                )
                if inserted:
                    persisted_compliance += 1
            for c_ev in emitted_counts:
                _, inserted = store.ingest_count_event(
                    db,
                    CountEventIn(
                        camera_id=c_ev.camera_id,
                        occurred_at=c_ev.occurred_at,
                        track_id=c_ev.track_id,
                        class_name=c_ev.class_name,
                        mode=c_ev.mode,
                        direction=c_ev.direction,
                        count=c_ev.count,
                        confidence=c_ev.confidence,
                        model_version=c_ev.model_version,
                        config_version=c_ev.config_version,
                        idempotency_key=c_ev.idempotency_key,
                    ),
                )
                if inserted:
                    persisted_counts += 1
            store.ingest_camera_health(
                db,
                CameraHealthIn(
                    camera_id=camera_id,
                    state="online" if feasibility_passed else "degraded",
                    occurred_at=datetime.now(timezone.utc),
                    reason=f"live-analyzed {media_type}: {filename}",
                ),
            )

        store.log_audit(
            db,
            actor=actor,
            action="analyze_media_stream",
            target=f"{camera_id}:{filename}",
        )

        final_result = MediaAnalysisResult(
            media_type=media_type,
            filename=filename,
            camera_id=camera_id,
            width=width,
            height=height,
            fps=round(src_fps, 2),
            frames_processed=processed,
            sharpness_median=round(sharpness_median, 2),
            blur_rate=round(blur_rate, 3),
            feasibility_passed=feasibility_passed,
            feasibility_notes=notes,
            people_detected=len(all_person_ids),
            utensils_detected=len(all_utensil_ids),
            detections_sample=[
                {
                    "track_id": p.track_id,
                    "bbox": list(p.bbox),
                    "confidence": p.confidence,
                    "ppe": p.ppe,
                }
                for p in best_people
            ],
            compliance_events=[
                {
                    "item": e.item,
                    "status": e.status,
                    "track_id": e.track_id,
                    "confidence": round(e.confidence, 3),
                    "occurred_at": e.occurred_at.isoformat(),
                }
                for e in emitted_compliance
            ],
            count_events=[
                {
                    "class_name": c.class_name,
                    "mode": c.mode,
                    "direction": c.direction,
                    "count": c.count,
                    "occurred_at": c.occurred_at.isoformat(),
                }
                for c in emitted_counts
            ],
            persisted_compliance=persisted_compliance,
            persisted_counts=persisted_counts,
            annotated_evidence_key=ev_obj.opaque_key,
            annotated_preview_url=preview_url,
            annotated_video_key=stream_video_key,
            annotated_video_url=stream_video_url,
            model_version=model_version,
            disclaimer=(
                "Live preview stream using OpenCV HOG+face/contour detectors and local baseline "
                "classifier (abstains as not_assessable when no trained kitchen model is present)."
            ),
        )
        yield {"type": "complete", "result": asdict(final_result)}
    finally:
        if stream_recorder is not None:
            stream_recorder.cleanup()
        if cap is not None:
            cap.release()
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink()
