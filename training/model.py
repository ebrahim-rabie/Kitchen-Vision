import math
from pathlib import Path
from typing import Any

from training.dataset import Annotation
from training.features import FEATURE_DIM, extract_features, load_image
from training.labels import ASSESSABLE_STATES, ITEMS
from training.utils import iso_now, read_json, sha256_file, write_json
from worker.pipeline.frame_types import BBox

MAX_DISTANCE = 3.0
MIN_CONFIDENCE = 0.55


class StatisticalPPEModel:
    def __init__(
        self,
        means: dict[tuple[str, str], Any],
        stds: dict[tuple[str, str], Any],
        metadata: dict[str, Any],
    ) -> None:
        self.means = means
        self.stds = stds
        self.metadata = metadata

    @classmethod
    def train(
        cls,
        rows: list[Annotation],
        version: str,
        source_checksum: str,
        label_guide_version: str = "label-guide-v1",
    ) -> "StatisticalPPEModel":
        import numpy as np

        groups: dict[tuple[str, str], list[list[float]]] = {}
        for row in rows:
            if row.state not in ASSESSABLE_STATES:
                continue
            if row.visibility not in ("visible", "partly_visible"):
                continue
            features = extract_features(load_image(row.image_path), row.bbox)
            groups.setdefault((row.item, row.state), []).append(features)
        means: dict[tuple[str, str], Any] = {}
        stds: dict[tuple[str, str], Any] = {}
        for item in ITEMS:
            for state in ASSESSABLE_STATES:
                values = groups.get((item, state), [])
                if values:
                    array = np.asarray(values, dtype=float)
                    means[(item, state)] = array.mean(axis=0)
                    stds[(item, state)] = array.std(axis=0) + 1e-4
                else:
                    means[(item, state)] = np.zeros(FEATURE_DIM, dtype=float)
                    stds[(item, state)] = np.ones(FEATURE_DIM, dtype=float)
        metadata = {
            "version": version,
            "task": "person_ppe_region",
            "items": list(ITEMS),
            "states": list(ASSESSABLE_STATES),
            "feature_dim": FEATURE_DIM,
            "source_checksum": source_checksum,
            "label_guide_version": label_guide_version,
            "created_at": iso_now(),
            "trained_rows": sum(len(values) for values in groups.values()),
        }
        return cls(means, stds, metadata)

    @classmethod
    def load(cls, model_dir: Path) -> "StatisticalPPEModel":
        import numpy as np

        arrays = np.load(model_dir / "model.npz", allow_pickle=False)
        means: dict[tuple[str, str], Any] = {}
        stds: dict[tuple[str, str], Any] = {}
        for item in ITEMS:
            for state in ASSESSABLE_STATES:
                means[(item, state)] = np.asarray(arrays[f"{item}|{state}|mean"], dtype=float)
                stds[(item, state)] = np.asarray(arrays[f"{item}|{state}|std"], dtype=float)
        metadata = read_json(model_dir / "metadata.json")
        return cls(means, stds, metadata)

    @property
    def version(self) -> str:
        return str(self.metadata["version"])

    def save(self, model_dir: Path) -> Path:
        import numpy as np

        model_dir.mkdir(parents=True, exist_ok=True)
        arrays: dict[str, Any] = {}
        for key, mean in self.means.items():
            arrays[f"{key[0]}|{key[1]}|mean"] = mean
            arrays[f"{key[0]}|{key[1]}|std"] = self.stds[key]
        model_path = model_dir / "model.npz"
        np.savez_compressed(model_path, **arrays)
        metadata = dict(self.metadata)
        metadata["checksum"] = sha256_file(model_path)
        write_json(model_dir / "metadata.json", metadata)
        return model_dir

    def predict(self, image: object, bbox: BBox, item: str) -> tuple[str, float]:
        import numpy as np

        if item not in ITEMS:
            raise ValueError(f"Unknown item: {item}")
        features = np.asarray(extract_features(image, bbox), dtype=float)
        distances = {}
        for state in ASSESSABLE_STATES:
            delta = (features - self.means[(item, state)]) / self.stds[(item, state)]
            distances[state] = float(np.sqrt(np.mean(delta**2)))
        best = min(distances, key=lambda state: distances[state])
        ranked = sorted(distances.values())
        margin = ranked[1] - ranked[0]
        confidence = 1.0 / (1.0 + math.exp(-margin * 4.0))
        if distances[best] > MAX_DISTANCE or confidence < MIN_CONFIDENCE:
            return "not_assessable", confidence
        return best, confidence
