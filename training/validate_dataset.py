import argparse
import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from training.dataset import load_prepared_manifest
from training.labels import ITEMS
from training.utils import read_json


@dataclass(frozen=True)
class DatasetValidationReport:
    manifest: str
    total_rows: int
    authorization: str
    is_synthetic_only: bool
    split_counts: dict[str, int]
    item_state_counts: dict[str, int]
    leaked_clips: tuple[str, ...]
    invalid_occluded_absent_rows: int
    missing_images: int
    below_pilot_minimum: tuple[str, ...]
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    passed: bool


def validate_prepared_dataset(
    manifest_path: Path,
    min_per_state: int = 200,
    skip_image_check: bool = False,
    allow_synthetic: bool = False,
) -> DatasetValidationReport:
    rows = load_prepared_manifest(manifest_path)
    splits_path = manifest_path.parent / "splits.json"
    meta = read_json(splits_path) if splits_path.is_file() else {}
    authorization = str(meta.get("source_authorization", "")).strip()
    is_synthetic = authorization == "synthetic-smoke-only"

    errors: list[str] = []
    warnings: list[str] = []

    if not authorization:
        errors.append("Missing source_authorization in splits.json")
    elif is_synthetic and not allow_synthetic:
        warnings.append(
            "Dataset uses synthetic-smoke-only authorization; not valid for pilot sign-off"
        )

    clip_to_splits: dict[str, set[str]] = {}
    split_counter: Counter[str] = Counter()
    item_state_counter: Counter[str] = Counter()
    invalid_occluded_absent = 0
    missing_images = 0

    for row in rows:
        clip_to_splits.setdefault(row.clip_id, set()).add(row.split)
        split_counter[row.split] += 1
        item_state_counter[f"{row.item}:{row.state}"] += 1
        if row.visibility in ("occluded", "too_small") and row.state == "absent":
            invalid_occluded_absent += 1
        if not skip_image_check and not row.image_path.is_file():
            missing_images += 1

    leaked = tuple(sorted(cid for cid, splits in clip_to_splits.items() if len(splits) > 1))
    if leaked:
        errors.append(f"Clip leakage across train/val/test splits: {', '.join(leaked[:5])}")
    if invalid_occluded_absent > 0:
        errors.append(
            f"Found {invalid_occluded_absent} rows marked 'absent' "
            "despite occluded/too_small visibility"
        )
    if missing_images > 0:
        errors.append(f"Missing {missing_images} referenced image files")

    below_min: list[str] = []
    for item in ITEMS:
        for state in ("present", "absent", "not_assessable"):
            key = f"{item}:{state}"
            if item_state_counter.get(key, 0) < min_per_state:
                below_min.append(f"{key}={item_state_counter.get(key, 0)}<{min_per_state}")
    if below_min:
        warnings.append(f"Below pilot volume minimum ({min_per_state}): {', '.join(below_min)}")

    return DatasetValidationReport(
        manifest=str(manifest_path),
        total_rows=len(rows),
        authorization=authorization,
        is_synthetic_only=is_synthetic,
        split_counts=dict(split_counter),
        item_state_counts=dict(sorted(item_state_counter.items())),
        leaked_clips=leaked,
        invalid_occluded_absent_rows=invalid_occluded_absent,
        missing_images=missing_images,
        below_pilot_minimum=tuple(below_min),
        errors=tuple(errors),
        warnings=tuple(warnings),
        passed=len(errors) == 0,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate Stage 3 prepared dataset readiness")
    parser.add_argument("--manifest", type=Path, default=Path("data/dataset/manifest.csv"))
    parser.add_argument("--min-per-state", type=int, default=200)
    parser.add_argument("--skip-image-check", action="store_true")
    parser.add_argument("--allow-synthetic", action="store_true")
    parser.add_argument("--strict-volume", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = validate_prepared_dataset(
        manifest_path=args.manifest,
        min_per_state=args.min_per_state,
        skip_image_check=args.skip_image_check,
        allow_synthetic=args.allow_synthetic,
    )
    print(json.dumps(asdict(report), indent=2))
    if not report.passed or (args.strict_volume and report.below_pilot_minimum):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
