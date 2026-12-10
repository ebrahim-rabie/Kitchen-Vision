import argparse
import json
from pathlib import Path

from training.dataset import load_prepared_manifest
from training.metrics import evaluate
from training.model import StatisticalPPEModel
from training.results import upsert_result
from training.utils import write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate a PPE model artifact")
    parser.add_argument("--model", type=Path, default=Path("data/models/hist-ppe-v1"))
    parser.add_argument("--manifest", type=Path, default=Path("data/dataset/manifest.csv"))
    parser.add_argument("--split", default="test")
    parser.add_argument("--results", type=Path, default=Path("training/RESULTS.md"))
    parser.add_argument("--notes", default="synthetic smoke only - not accuracy evidence")
    parser.add_argument("--no-update-results", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    model = StatisticalPPEModel.load(args.model)
    rows = load_prepared_manifest(args.manifest)
    metrics = evaluate(model, rows, args.split)
    metrics_path = args.model / f"metrics-{args.split}.json"
    write_json(metrics_path, metrics)
    if not args.no_update_results:
        upsert_result(args.results, metrics_path, args.notes)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
