import argparse
import json
from pathlib import Path

from training.dataset import load_prepared_manifest
from training.model import StatisticalPPEModel
from training.utils import read_json, sha256_file


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train a baseline PPE region classifier")
    parser.add_argument("--manifest", type=Path, default=Path("data/dataset/manifest.csv"))
    parser.add_argument("--split", default="train")
    parser.add_argument("--version", default="hist-ppe-v1")
    parser.add_argument("--output", type=Path, default=Path("data/models/hist-ppe-v1"))
    parser.add_argument("--label-guide-version", default="label-guide-v1")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rows = [row for row in load_prepared_manifest(args.manifest) if row.split == args.split]
    if not rows:
        raise SystemExit(f"No annotations in split: {args.split}")
    splits_path = args.manifest.parent / "splits.json"
    source_checksum = (
        str(read_json(splits_path).get("source_checksum", ""))
        if splits_path.is_file()
        else sha256_file(args.manifest)
    )
    model = StatisticalPPEModel.train(
        rows,
        version=args.version,
        source_checksum=source_checksum,
        label_guide_version=args.label_guide_version,
    )
    output_dir = model.save(args.output)
    summary = {
        "model": str(output_dir),
        "version": model.version,
        "split": args.split,
        "trained_rows": model.metadata["trained_rows"],
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
