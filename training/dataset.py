import csv
import hashlib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from training.labels import ANNOTATION_COLUMNS, ITEMS, SPLITS, STATES, VISIBILITIES
from training.utils import write_json


@dataclass(frozen=True)
class Annotation:
    clip_id: str
    frame_id: str
    image_path: Path
    item: str
    state: str
    visibility: str
    bbox: tuple[float, float, float, float]
    split: str = ""


def annotation_from_row(row: dict[str, str], base_dir: Path) -> Annotation:
    missing = [column for column in ANNOTATION_COLUMNS if column not in row]
    if missing:
        raise ValueError(f"Missing annotation columns: {', '.join(missing)}")
    try:
        bbox = (
            float(row["bbox_x1"]),
            float(row["bbox_y1"]),
            float(row["bbox_x2"]),
            float(row["bbox_y2"]),
        )
    except ValueError as exc:
        raise ValueError(f"Invalid bbox in row: {row}") from exc
    if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
        raise ValueError(f"Bbox must have positive area: {row}")
    if row["item"] not in ITEMS:
        raise ValueError(f"Unknown item: {row['item']}")
    if row["state"] not in STATES:
        raise ValueError(f"Unknown state: {row['state']}")
    if row["visibility"] not in VISIBILITIES:
        raise ValueError(f"Unknown visibility: {row['visibility']}")
    raw_path = Path(row["image_path"])
    image_path = raw_path if raw_path.is_absolute() else base_dir / raw_path
    return Annotation(
        clip_id=row["clip_id"],
        frame_id=row["frame_id"],
        image_path=image_path.resolve(),
        item=row["item"],
        state=row["state"],
        visibility=row["visibility"],
        bbox=bbox,
        split=row.get("split", ""),
    )


def read_annotations(path: Path) -> list[Annotation]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = [
            annotation_from_row({key: str(value) for key, value in row.items()}, path.parent)
            for row in reader
        ]
    if not rows:
        raise ValueError(f"No annotations found in {path}")
    return rows


def split_for_clip(clip_id: str, seed: int, ratios: dict[str, float]) -> str:
    digest = hashlib.sha256(f"{seed}:{clip_id}".encode()).digest()
    value = int.from_bytes(digest[:8], "big") / float(2**64)
    if value < ratios["train"]:
        return "train"
    if value < ratios["train"] + ratios["val"]:
        return "val"
    return "test"


def prepare_annotations(
    rows: list[Annotation], seed: int, ratios: dict[str, float]
) -> list[Annotation]:
    if round(sum(ratios.values()), 6) != 1.0:
        raise ValueError("Split ratios must sum to 1.0")
    if any(ratio < 0 for ratio in ratios.values()):
        raise ValueError("Split ratios must be non-negative")
    clip_splits = {row.clip_id: split_for_clip(row.clip_id, seed, ratios) for row in rows}
    return [replace(row, split=clip_splits[row.clip_id]) for row in rows]


def annotation_row(row: Annotation) -> dict[str, str]:
    return {
        "clip_id": row.clip_id,
        "frame_id": row.frame_id,
        "image_path": str(row.image_path),
        "item": row.item,
        "state": row.state,
        "visibility": row.visibility,
        "bbox_x1": str(row.bbox[0]),
        "bbox_y1": str(row.bbox[1]),
        "bbox_x2": str(row.bbox[2]),
        "bbox_y2": str(row.bbox[3]),
        "split": row.split,
    }


def write_prepared_dataset(
    rows: list[Annotation], output_dir: Path, metadata: dict[str, Any]
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "manifest.csv"
    fieldnames = list(ANNOTATION_COLUMNS) + ["split"]
    with manifest_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(annotation_row(row))
    counts = {split: 0 for split in SPLITS}
    clips: dict[str, str] = {}
    for row in rows:
        counts[row.split] += 1
        clips[row.clip_id] = row.split
    payload = dict(metadata)
    payload["counts"] = counts
    payload["clips"] = clips
    splits_path = output_dir / "splits.json"
    write_json(splits_path, payload)
    return {"manifest": manifest_path, "splits": splits_path, "counts": counts}


def load_prepared_manifest(path: Path) -> list[Annotation]:
    rows = read_annotations(path)
    for row in rows:
        if row.split not in SPLITS:
            raise ValueError(f"Unknown split: {row.split}")
    return rows
