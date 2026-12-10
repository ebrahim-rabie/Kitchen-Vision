from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

BBox = tuple[float, float, float, float]
PPEState = Literal["present", "absent", "not_assessable", "not_applicable"]
Visibility = Literal["visible", "partly_visible", "occluded", "too_small"]


@dataclass(frozen=True)
class Frame:
    camera_id: str
    timestamp: datetime
    image: object | None = None


@dataclass(frozen=True)
class BodyRegionObservation:
    name: str
    bbox: BBox
    visibility: Visibility
    area_pixels: float = 0.0


@dataclass(frozen=True)
class PPEPrediction:
    state: PPEState
    confidence: float
    evidence_bbox: BBox | None = None


@dataclass(frozen=True)
class PersonObservation:
    track_id: str
    bbox: BBox
    person_confidence: float
    regions: tuple[BodyRegionObservation, ...] = ()
    ppe: dict[str, PPEPrediction] = field(default_factory=dict)


@dataclass(frozen=True)
class UtensilObservation:
    track_id: str
    class_name: str
    bbox: BBox
    confidence: float


@dataclass(frozen=True)
class FrameResult:
    camera_id: str
    timestamp: datetime
    model_version: str
    config_version: str
    people: tuple[PersonObservation, ...] = ()
    utensils: tuple[UtensilObservation, ...] = ()
