import hashlib
from pathlib import Path
from typing import Any, Protocol

from worker.pipeline.frame_types import (
    BBox,
    BodyRegionObservation,
    Frame,
    PersonObservation,
    PPEPrediction,
    UtensilObservation,
    Visibility,
)
from worker.tracking.iou_tracker import DetectionInput, IoUTracker, TrackedDetection, bbox_area


class ObjectDetector(Protocol):
    version: str

    def detect(self, frame: Frame) -> list[DetectionInput]: ...


class RegionClassifier(Protocol):
    def predict_region(self, image: object, bbox: BBox, item: str) -> PPEPrediction: ...


def containment_ratio(inner: BBox, outer: BBox) -> float:
    inner_area = bbox_area(inner)
    if inner_area <= 0.0:
        return 0.0
    ix1 = max(inner[0], outer[0])
    iy1 = max(inner[1], outer[1])
    ix2 = min(inner[2], outer[2])
    iy2 = min(inner[3], outer[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    return inter / inner_area


def associate_region_to_person(
    region_bbox: BBox,
    people: list[TrackedDetection],
    min_containment: float = 0.5,
    ambiguity_margin: float = 0.15,
) -> str | None:
    scored = [
        (containment_ratio(region_bbox, person.bbox), person.track_id)
        for person in people
    ]
    scored = [item for item in scored if item[0] >= min_containment]
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    if len(scored) > 1 and (scored[0][0] - scored[1][0]) < ambiguity_margin:
        return None
    return scored[0][1]


def verify_artifact_checksum(path: Path, expected_sha256: str) -> None:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected_sha256:
        raise ValueError(f"Checksum mismatch for {path}: expected {expected_sha256}, got {digest}")


def load_onnx_session(model_path: Path, expected_sha256: str | None = None) -> Any:
    if expected_sha256 is not None:
        verify_artifact_checksum(model_path, expected_sha256)
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise RuntimeError(
            "onnxruntime is not installed. Install onnxruntime or onnxruntime-gpu "
            "before loading ONNX model weights."
        ) from exc
    return ort.InferenceSession(str(model_path))


class TrackedPersonPPEAdapter:
    """Framework-neutral Person + Body Region + PPE Classifier adapter."""

    def __init__(
        self,
        detector: ObjectDetector,
        classifier: RegionClassifier,
        tracker: IoUTracker | None = None,
        item_regions: dict[str, str] | None = None,
        min_region_area: dict[str, float] | None = None,
    ) -> None:
        self.detector = detector
        self.classifier = classifier
        self.tracker = tracker or IoUTracker(prefix="person")
        self.version = detector.version
        self.item_regions = item_regions or {
            "hair_cover": "head",
            "gloves": "hands",
            "mask": "head",
        }
        self.min_region_area = min_region_area or {"head": 1200.0, "hands": 625.0}

    def predict(self, frame: Frame) -> list[PersonObservation]:
        detections = self.detector.detect(frame)
        person_dets = [d for d in detections if d.class_name == "person"]
        region_dets = [d for d in detections if d.class_name in ("head", "hands")]

        tracked_people = self.tracker.update(frame.camera_id, person_dets)
        regions_by_person: dict[str, list[BodyRegionObservation]] = {
            p.track_id: [] for p in tracked_people
        }

        for reg in region_dets:
            owner_id = associate_region_to_person(reg.bbox, tracked_people)
            if owner_id is None:
                continue
            area = bbox_area(reg.bbox)
            min_area = self.min_region_area.get(reg.class_name, 0.0)
            visibility: Visibility = "too_small" if area < min_area else "visible"
            regions_by_person[owner_id].append(
                BodyRegionObservation(
                    name=reg.class_name,
                    bbox=reg.bbox,
                    visibility=visibility,
                    area_pixels=area,
                )
            )

        results: list[PersonObservation] = []
        for person in tracked_people:
            person_regions = tuple(regions_by_person[person.track_id])
            ppe_map: dict[str, PPEPrediction] = {}
            for item, region_name in self.item_regions.items():
                region = next((r for r in person_regions if r.name == region_name), None)
                if region is None or region.visibility in ("occluded", "too_small"):
                    ppe_map[item] = PPEPrediction(state="not_assessable", confidence=0.0)
                elif frame.image is None:
                    ppe_map[item] = PPEPrediction(
                        state="not_assessable", confidence=0.0, evidence_bbox=region.bbox
                    )
                else:
                    ppe_map[item] = self.classifier.predict_region(frame.image, region.bbox, item)
            results.append(
                PersonObservation(
                    track_id=person.track_id,
                    bbox=person.bbox,
                    person_confidence=person.confidence,
                    regions=person_regions,
                    ppe=ppe_map,
                )
            )
        return results


class TrackedUtensilAdapter:
    """Framework-neutral Utensil detector + per-camera tracker adapter."""

    def __init__(
        self,
        detector: ObjectDetector,
        tracker: IoUTracker | None = None,
        allowed_classes: tuple[str, ...] = ("cup", "plate", "plate_stack"),
    ) -> None:
        self.detector = detector
        self.tracker = tracker or IoUTracker(prefix="utensil")
        self.allowed_classes = allowed_classes
        self.version = detector.version

    def predict(self, frame: Frame) -> list[UtensilObservation]:
        detections = [
            d for d in self.detector.detect(frame) if d.class_name in self.allowed_classes
        ]
        tracked = self.tracker.update(frame.camera_id, detections)
        return [
            UtensilObservation(
                track_id=t.track_id,
                class_name=t.class_name,
                bbox=t.bbox,
                confidence=t.confidence,
            )
            for t in tracked
        ]
