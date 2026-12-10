from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from worker.logic.count_events import CountEventDraft
from worker.logic.ppe_state_machine import ComplianceEventDraft


@dataclass(frozen=True)
class GroundTruthViolation:
    item: str
    start_sec: float
    end_sec: float


@dataclass(frozen=True)
class ClipRegressionReport:
    duration_seconds: float
    ppe_tp: int
    ppe_fp: int
    ppe_fn: int
    ppe_precision: float
    ppe_recall: float
    false_alerts_per_hour: float
    count_mae: float
    count_ape_by_class: dict[str, float]
    count_bias_by_class: dict[str, int]
    passed: bool


def evaluate_clip_events(
    clip_start: datetime,
    duration_seconds: float,
    emitted_compliance: list[ComplianceEventDraft],
    emitted_counts: list[CountEventDraft],
    gt_violations: list[GroundTruthViolation],
    gt_counts: dict[str, int],
    tolerance_seconds: float = 2.0,
    min_precision: float = 0.90,
    min_recall: float = 0.80,
    max_false_alerts_per_hour: float = 2.0,
    max_count_ape: float = 0.10,
    max_count_mae: float = 1.0,
) -> ClipRegressionReport:
    violations = [e for e in emitted_compliance if e.status == "violation"]
    matched_gt: set[int] = set()
    tp = 0
    fp = 0

    for event in violations:
        rel_sec = (event.occurred_at - clip_start).total_seconds()
        hit_idx: int | None = None
        for idx, gt in enumerate(gt_violations):
            if idx in matched_gt or gt.item != event.item:
                continue
            if (gt.start_sec - tolerance_seconds) <= rel_sec <= (gt.end_sec + tolerance_seconds):
                hit_idx = idx
                break
        if hit_idx is not None:
            matched_gt.add(hit_idx)
            tp += 1
        else:
            fp += 1

    fn = len(gt_violations) - len(matched_gt)
    precision = tp / (tp + fp) if (tp + fp) > 0 else (1.0 if not gt_violations else 0.0)
    recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    hours = max(duration_seconds / 3600.0, 1e-6)
    false_per_hour = fp / hours

    pred_counts: Counter[str] = Counter()
    for c_ev in emitted_counts:
        pred_counts[c_ev.class_name] += c_ev.count

    all_classes = sorted(set(gt_counts) | set(pred_counts))
    ape_by_class: dict[str, float] = {}
    bias_by_class: dict[str, int] = {}
    abs_errors: list[int] = []

    for cls in all_classes:
        true_val = gt_counts.get(cls, 0)
        pred_val = pred_counts.get(cls, 0)
        err = pred_val - true_val
        bias_by_class[cls] = err
        abs_errors.append(abs(err))
        if true_val >= 10:
            ape_by_class[cls] = round(abs(err) / true_val, 4)

    mae = sum(abs_errors) / len(abs_errors) if abs_errors else 0.0
    ape_ok = all(val <= max_count_ape for val in ape_by_class.values())
    passed = (
        precision >= min_precision
        and recall >= min_recall
        and false_per_hour <= max_false_alerts_per_hour
        and mae <= max_count_mae
        and ape_ok
    )

    return ClipRegressionReport(
        duration_seconds=duration_seconds,
        ppe_tp=tp,
        ppe_fp=fp,
        ppe_fn=fn,
        ppe_precision=round(precision, 4),
        ppe_recall=round(recall, 4),
        false_alerts_per_hour=round(false_per_hour, 4),
        count_mae=round(mae, 4),
        count_ape_by_class=ape_by_class,
        count_bias_by_class=bias_by_class,
        passed=passed,
    )
