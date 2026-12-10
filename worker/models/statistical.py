from pathlib import Path
from typing import cast

from training.model import StatisticalPPEModel
from worker.pipeline.frame_types import BBox, PPEPrediction, PPEState


class StatisticalRegionClassifier:
    def __init__(self, model_dir: Path) -> None:
        self.model = StatisticalPPEModel.load(model_dir)

    def predict_region(self, image: object, bbox: BBox, item: str) -> PPEPrediction:
        state, confidence = self.model.predict(image, bbox, item)
        return PPEPrediction(
            state=cast(PPEState, state),
            confidence=confidence,
            evidence_bbox=bbox,
        )
