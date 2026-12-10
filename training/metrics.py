from time import perf_counter
from typing import Any

from training.dataset import Annotation
from training.features import load_image
from training.labels import ASSESSABLE_STATES, ITEMS
from training.model import StatisticalPPEModel


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return ordered[index]


def evaluate(model: StatisticalPPEModel, rows: list[Annotation], split: str) -> dict[str, Any]:
    selected = [row for row in rows if row.split == split]
    confusion = {
        (item, state): {"tp": 0, "fp": 0, "fn": 0}
        for item in ITEMS
        for state in ASSESSABLE_STATES
    }
    latencies: list[float] = []
    assessable = 0
    unclear = 0
    for row in selected:
        if row.state not in ASSESSABLE_STATES:
            unclear += 1
            continue
        if row.visibility not in ("visible", "partly_visible"):
            unclear += 1
            continue
        image = load_image(row.image_path)
        started = perf_counter()
        prediction, _ = model.predict(image, row.bbox, row.item)
        latencies.append((perf_counter() - started) * 1000.0)
        if prediction not in ASSESSABLE_STATES:
            unclear += 1
            continue
        assessable += 1
        for state in ASSESSABLE_STATES:
            cell = confusion[(row.item, state)]
            actual = row.state == state
            predicted = prediction == state
            if actual and predicted:
                cell["tp"] += 1
            elif predicted and not actual:
                cell["fp"] += 1
            elif actual and not predicted:
                cell["fn"] += 1
    precisions = []
    recalls = []
    for item in ITEMS:
        for state in ASSESSABLE_STATES:
            cell = confusion[(item, state)]
            if cell["tp"] + cell["fp"]:
                precisions.append(cell["tp"] / (cell["tp"] + cell["fp"]))
            if cell["tp"] + cell["fn"]:
                recalls.append(cell["tp"] / (cell["tp"] + cell["fn"]))
    samples = len(selected)
    return {
        "split": split,
        "model_version": model.version,
        "samples": samples,
        "assessable": assessable,
        "coverage": assessable / samples if samples else 0.0,
        "unclear_rate": unclear / samples if samples else 0.0,
        "precision": sum(precisions) / len(precisions) if precisions else 0.0,
        "recall": sum(recalls) / len(recalls) if recalls else 0.0,
        "p95_latency_ms": _percentile(latencies, 0.95),
        "confusion": {f"{item}|{state}": values for (item, state), values in confusion.items()},
    }
