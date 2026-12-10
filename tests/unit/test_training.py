from pathlib import Path

import pytest

from training.dataset import (
    load_prepared_manifest,
    prepare_annotations,
    read_annotations,
    write_prepared_dataset,
)
from training.features import load_image
from training.make_sample_dataset import generate_sample_dataset
from training.metrics import evaluate
from training.model import StatisticalPPEModel
from training.results import upsert_result
from training.utils import write_json
from worker.models.statistical import StatisticalRegionClassifier

RATIOS = {"train": 0.7, "val": 0.15, "test": 0.15}


def _write_manifest(path: Path, state: str = "present") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "clip_id,frame_id,image_path,item,state,visibility,bbox_x1,bbox_y1,bbox_x2,bbox_y2\n"
        f"clip-a,00,image.png,gloves,{state},visible,0,0,10,10\n",
        encoding="utf-8",
    )
    return path


def test_training_pipeline_smoke(tmp_path: Path) -> None:
    sample_manifest = generate_sample_dataset(tmp_path / "sample", clips=12, per_clip=2)
    prepared = prepare_annotations(read_annotations(sample_manifest), seed=42, ratios=RATIOS)
    prepared_dir = tmp_path / "prepared"
    result = write_prepared_dataset(prepared, prepared_dir, {"source_checksum": "abc123"})
    manifest = result["manifest"]
    rows = load_prepared_manifest(manifest)

    train_rows = [row for row in rows if row.split == "train"]
    model = StatisticalPPEModel.train(train_rows, version="test-model-v1", source_checksum="abc123")
    model_dir = model.save(tmp_path / "model")
    loaded = StatisticalPPEModel.load(model_dir)

    metrics = evaluate(loaded, rows, "test")
    assert result["counts"]["test"] > 0
    assert metrics["samples"] == result["counts"]["test"]
    assert float(metrics["coverage"]) > 0.8
    assert float(metrics["precision"]) > 0.8
    assert float(metrics["recall"]) > 0.8
    assert (model_dir / "model.npz").is_file()
    assert (model_dir / "metadata.json").is_file()

    results_path = tmp_path / "RESULTS.md"
    results_path.write_text("| Model | Task | Split |\n|---|---|---|\n", encoding="utf-8")
    metrics_path = tmp_path / "metrics.json"
    write_json(metrics_path, metrics)
    upsert_result(results_path, metrics_path)
    upsert_result(results_path, metrics_path)
    assert results_path.read_text(encoding="utf-8").count("| test-model-v1 |") == 1

    classifier = StatisticalRegionClassifier(model_dir)
    sample_row = train_rows[0]
    prediction = classifier.predict_region(
        load_image(sample_row.image_path), sample_row.bbox, sample_row.item
    )
    assert prediction.evidence_bbox == sample_row.bbox


def test_prepare_rejects_invalid_ratios(tmp_path: Path) -> None:
    rows = read_annotations(_write_manifest(tmp_path / "manifest.csv"))
    with pytest.raises(ValueError, match="sum to 1.0"):
        prepare_annotations(rows, seed=42, ratios={"train": 0.5, "val": 0.2, "test": 0.2})


def test_read_annotations_rejects_unknown_state(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path / "manifest.csv", state="maybe")
    with pytest.raises(ValueError, match="Unknown state"):
        read_annotations(manifest)
