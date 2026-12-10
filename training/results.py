from pathlib import Path
from typing import Any

from training.utils import read_json


def _result_row(metrics: dict[str, Any], notes: str) -> str:
    def number(key: str) -> str:
        value = metrics.get(key, 0.0)
        return f"{float(value):.3f}"

    return (
        f"| {metrics['model_version']} | person_ppe_region | {metrics['split']} | "
        f"{number('precision')} | {number('recall')} | {number('coverage')} | "
        f"{number('unclear_rate')} | n/a | n/a | {number('p95_latency_ms')} | {notes} |"
    )


def upsert_result(
    results_path: Path, metrics_path: Path, notes: str = "color-histogram baseline"
) -> None:
    metrics = read_json(metrics_path)
    row = _result_row(metrics, notes)
    prefix = f"| {metrics['model_version']} | person_ppe_region | {metrics['split']} |"
    lines = results_path.read_text(encoding="utf-8").splitlines() if results_path.exists() else []
    for index, line in enumerate(lines):
        if line.startswith(prefix):
            lines[index] = row
            break
    else:
        insert_at = next(
            (index + 1 for index, line in enumerate(lines) if line.startswith("|---")),
            len(lines),
        )
        lines.insert(insert_at, row)
    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
