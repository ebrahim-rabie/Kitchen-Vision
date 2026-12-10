from datetime import datetime

from worker.pipeline.frame_types import (
    BodyRegionObservation,
    Frame,
    PersonObservation,
    PPEPrediction,
    UtensilObservation,
)


class MockPersonPPEModel:
    version = "mock-person-ppe-v1"

    def __init__(self, start: datetime) -> None:
        self.start = start

    def predict(self, frame: Frame) -> list[PersonObservation]:
        elapsed = (frame.timestamp - self.start).total_seconds()
        gloves_absent = 8.0 <= elapsed <= 14.0
        return [
            PersonObservation(
                track_id="person-1",
                bbox=(100.0, 80.0, 320.0, 520.0),
                person_confidence=0.98,
                regions=(
                    BodyRegionObservation(
                        name="head", bbox=(150.0, 90.0, 260.0, 200.0),
                        visibility="visible", area_pixels=12100.0
                    ),
                    BodyRegionObservation(
                        name="hands", bbox=(120.0, 360.0, 250.0, 420.0),
                        visibility="visible", area_pixels=7800.0
                    ),
                ),
                ppe={
                    "hair_cover": PPEPrediction(
                        state="present", confidence=0.96,
                        evidence_bbox=(150.0, 90.0, 260.0, 200.0)
                    ),
                    "gloves": PPEPrediction(
                        state="absent" if gloves_absent else "present",
                        confidence=0.93,
                        evidence_bbox=(120.0, 360.0, 250.0, 420.0),
                    ),
                    "mask": PPEPrediction(state="not_assessable", confidence=0.42),
                },
            )
        ]


class MockUtensilModel:
    version = "mock-utensil-v1"

    def __init__(self, start: datetime) -> None:
        self.start = start

    def predict(self, frame: Frame) -> list[UtensilObservation]:
        elapsed = (frame.timestamp - self.start).total_seconds()
        cup_y = -20.0 + elapsed * 2.0
        plate_y = 20.0 - elapsed * 2.0
        return [
            UtensilObservation(
                track_id="cup-1", class_name="cup",
                bbox=(50.0, cup_y - 5.0, 70.0, cup_y + 5.0), confidence=0.91
            ),
            UtensilObservation(
                track_id="plate-1", class_name="plate",
                bbox=(80.0, plate_y - 6.0, 100.0, plate_y + 6.0), confidence=0.88
            ),
        ]
