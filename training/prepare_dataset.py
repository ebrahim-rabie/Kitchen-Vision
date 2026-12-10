import argparse
import json
from pathlib import Path

from training.dataset import prepare_annotations, read_annotations, write_prepared_dataset
from training.utils import iso_now, sha256_file


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare a labeled PPE region dataset")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("data/dataset"))
    parser.add_argument("--dataset-version", default="dataset-v1")
    parser.add_argument("--authorization", required=True)
    parser.add_argument("--label-guide-version", default="label-guide-v1")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--train", type=float, default=0.7)
    parser.add_argument("--val", type=float, default=0.15)
    parser.add_argument("--test", type=float, default=0.15)
    parser.add_argument("--skip-image-check", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ratios = {"train": args.train, "val": args.val, "test": args.test}
    rows = read_annotations(args.input)
    prepared = prepare_annotations(rows, args.seed, ratios)
    if not args.skip_image_check:
        missing = sorted({str(row.image_path) for row in prepared if not row.image_path.is_file()})
        if missing:
            raise SystemExit(f"Missing image files: {', '.join(missing[:5])}")
    metadata = {
        "dataset_version": args.dataset_version,
        "source_authorization": args.authorization,
        "label_guide_version": args.label_guide_version,
        "source_manifest": str(args.input.resolve()),
        "source_checksum": sha256_file(args.input),
        "created_at": iso_now(),
        "seed": args.seed,
        "ratios": ratios,
        "rows": len(prepared),
    }
    result = write_prepared_dataset(prepared, args.output, metadata)
    summary = {
        "manifest": str(result["manifest"]),
        "splits": str(result["splits"]),
        "counts": result["counts"],
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
