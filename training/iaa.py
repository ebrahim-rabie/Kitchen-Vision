import argparse
import csv
import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from training.utils import write_json


@dataclass(frozen=True)
class Disagreement:
    key: str
    item: str
    label_a: str
    label_b: str


@dataclass(frozen=True)
class IAAReport:
    matched_items: int
    agreement_rate: float
    cohens_kappa: float
    krippendorffs_alpha: float
    per_item_kappa: dict[str, float]
    disagreements: tuple[Disagreement, ...]
    passed: bool


def cohens_kappa(labels_a: list[str], labels_b: list[str]) -> float:
    if len(labels_a) != len(labels_b) or not labels_a:
        raise ValueError("Label lists must be non-empty and equal length")
    n = len(labels_a)
    observed = sum(1 for a, b in zip(labels_a, labels_b, strict=True) if a == b) / n
    counts_a = Counter(labels_a)
    counts_b = Counter(labels_b)
    categories = set(counts_a) | set(counts_b)
    expected = sum((counts_a[cat] / n) * (counts_b[cat] / n) for cat in categories)
    if expected >= 1.0:
        return 1.0 if observed == 1.0 else 0.0
    return (observed - expected) / (1.0 - expected)


def krippendorffs_alpha_nominal(units: list[list[str]]) -> float:
    valid_units = [u for u in units if len(u) >= 2]
    if not valid_units:
        raise ValueError("Need at least one unit with >= 2 coder ratings")

    total_ratings = 0
    category_counts: Counter[str] = Counter()
    observed_disagreement_sum = 0.0

    for ratings in valid_units:
        m = len(ratings)
        total_ratings += m
        unit_counts = Counter(ratings)
        category_counts.update(unit_counts)
        # Number of unordered disagreeing pairs in this unit divided by (m - 1)
        agree_pairs = sum(c * (c - 1) for c in unit_counts.values())
        total_pairs = m * (m - 1)
        disagree_pairs = total_pairs - agree_pairs
        observed_disagreement_sum += disagree_pairs / (m - 1)

    d_o = observed_disagreement_sum / total_ratings
    total_all_pairs = total_ratings * (total_ratings - 1)
    if total_all_pairs == 0:
        return 1.0
    agree_all_pairs = sum(c * (c - 1) for c in category_counts.values())
    d_e = (total_all_pairs - agree_all_pairs) / total_all_pairs
    if d_e == 0.0:
        return 1.0 if d_o == 0.0 else 0.0
    return 1.0 - (d_o / d_e)


def _index_csv(path: Path) -> dict[tuple[str, str, str], dict[str, str]]:
    indexed: dict[tuple[str, str, str], dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            key = (row["clip_id"], row["frame_id"], row["item"])
            indexed[key] = row
    return indexed


def evaluate_double_labeled_csv(
    path_a: Path,
    path_b: Path,
    target_column: str = "state",
    min_kappa: float = 0.75,
    min_alpha: float = 0.80,
) -> IAAReport:
    rows_a = _index_csv(path_a)
    rows_b = _index_csv(path_b)
    common_keys = sorted(set(rows_a) & set(rows_b))
    if not common_keys:
        raise ValueError("No overlapping (clip_id, frame_id, item) keys between annotator files")

    labels_a: list[str] = []
    labels_b: list[str] = []
    units: list[list[str]] = []
    by_item: dict[str, tuple[list[str], list[str]]] = {}
    disagreements: list[Disagreement] = []

    for key in common_keys:
        val_a = rows_a[key][target_column]
        val_b = rows_b[key][target_column]
        labels_a.append(val_a)
        labels_b.append(val_b)
        units.append([val_a, val_b])
        pair = by_item.setdefault(key[2], ([], []))
        pair[0].append(val_a)
        pair[1].append(val_b)
        if val_a != val_b:
            disagreements.append(
                Disagreement(
                    key=f"{key[0]}:{key[1]}:{key[2]}",
                    item=key[2],
                    label_a=val_a,
                    label_b=val_b,
                )
            )

    agreement = sum(1 for a, b in zip(labels_a, labels_b, strict=True) if a == b) / len(labels_a)
    kappa = cohens_kappa(labels_a, labels_b)
    alpha = krippendorffs_alpha_nominal(units)
    per_item = {
        item: round(cohens_kappa(pair[0], pair[1]), 4) for item, pair in sorted(by_item.items())
    }
    passed = kappa >= min_kappa or alpha >= min_alpha

    return IAAReport(
        matched_items=len(common_keys),
        agreement_rate=round(agreement, 4),
        cohens_kappa=round(kappa, 4),
        krippendorffs_alpha=round(alpha, 4),
        per_item_kappa=per_item,
        disagreements=tuple(disagreements),
        passed=passed,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute Inter-Annotator Agreement (Cohen's kappa & Krippendorff's alpha)"
    )
    parser.add_argument("--annotator-a", type=Path, required=True)
    parser.add_argument("--annotator-b", type=Path, required=True)
    parser.add_argument("--column", default="state", choices=("state", "visibility"))
    parser.add_argument("--min-kappa", type=float, default=0.75)
    parser.add_argument("--min-alpha", type=float, default=0.80)
    parser.add_argument("--output", type=Path, default=None)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = evaluate_double_labeled_csv(
        path_a=args.annotator_a,
        path_b=args.annotator_b,
        target_column=args.column,
        min_kappa=args.min_kappa,
        min_alpha=args.min_alpha,
    )
    payload = asdict(report)
    if args.output is not None:
        write_json(args.output, payload)
    print(json.dumps(payload, indent=2))
    if not report.passed:
        raise SystemExit(
            f"IAA gate failed: kappa={report.cohens_kappa}, alpha={report.krippendorffs_alpha}"
        )


if __name__ == "__main__":
    main()
