import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from training.dataset import read_annotations
from training.utils import iso_now, sha256_file, write_json


@dataclass(frozen=True)
class FeasibilityThresholds:
    min_width: int = 1280
    min_height: int = 720
    min_fps: float = 15.0
    min_laplacian_var: float = 100.0
    max_blur_rejection_rate: float = 0.01
    min_head_area: float = 1600.0  # 40x40 px
    min_hand_area: float = 625.0  # 25x25 px
    min_ppe_area: float = 900.0  # 30x30 px


@dataclass(frozen=True)
class GateCheck:
    name: str
    measured: str
    threshold: str
    passed: bool
    note: str = ""


@dataclass(frozen=True)
class CameraAuditReport:
    camera_id: str
    video_path: str
    video_sha256: str
    audited_at: str
    width: int
    height: int
    fps: float
    sampled_frames: int
    median_laplacian_var: float
    blur_rejection_rate: float
    mean_brightness: float
    checks: tuple[GateCheck, ...]
    passed: bool


def audit_video(
    video_path: Path,
    camera_id: str,
    sample_fps: float = 1.0,
    max_samples: int = 120,
    thresholds: FeasibilityThresholds | None = None,
    sample_annotations: Path | None = None,
) -> CameraAuditReport:
    import cv2
    import numpy as np

    cfg = thresholds or FeasibilityThresholds()
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")

    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
    stride = max(int(round(fps / sample_fps)), 1) if fps > 0 and sample_fps > 0 else 1

    laplacian_vars: list[float] = []
    brightness_values: list[float] = []
    frame_idx = 0
    try:
        while len(laplacian_vars) < max_samples:
            ok, frame = capture.read()
            if not ok:
                break
            if frame_idx % stride == 0:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
                laplacian_vars.append(lap_var)
                brightness_values.append(float(gray.mean()))
            frame_idx += 1
    finally:
        capture.release()

    if not laplacian_vars:
        raise RuntimeError(f"No readable frames in video: {video_path}")

    median_lap = float(np.median(laplacian_vars))
    blurry = sum(1 for val in laplacian_vars if val < cfg.min_laplacian_var)
    blur_rate = blurry / len(laplacian_vars)
    mean_brightness = float(np.mean(brightness_values))

    checks: list[GateCheck] = [
        GateCheck(
            name="resolution",
            measured=f"{width}x{height}",
            threshold=f">={cfg.min_width}x{cfg.min_height}",
            passed=width >= cfg.min_width and height >= cfg.min_height,
        ),
        GateCheck(
            name="fps",
            measured=f"{fps:.2f}",
            threshold=f">={cfg.min_fps:.1f}",
            passed=fps >= cfg.min_fps,
        ),
        GateCheck(
            name="focus_sharpness",
            measured=f"{median_lap:.1f}",
            threshold=f">={cfg.min_laplacian_var:.1f}",
            passed=median_lap >= cfg.min_laplacian_var,
        ),
        GateCheck(
            name="motion_blur_rate",
            measured=f"{blur_rate:.3f}",
            threshold=f"<{cfg.max_blur_rejection_rate:.3f}",
            passed=blur_rate < cfg.max_blur_rejection_rate,
        ),
    ]

    if sample_annotations is not None:
        rows = read_annotations(sample_annotations)
        for item, min_area in (
            ("hair_cover", cfg.min_head_area),
            ("mask", cfg.min_head_area),
            ("gloves", cfg.min_hand_area),
        ):
            areas = [
                (r.bbox[2] - r.bbox[0]) * (r.bbox[3] - r.bbox[1])
                for r in rows
                if r.item == item and r.visibility in ("visible", "partly_visible")
            ]
            if areas:
                median_area = float(np.median(areas))
                checks.append(
                    GateCheck(
                        name=f"region_area_{item}",
                        measured=f"{median_area:.0f} px^2",
                        threshold=f">={min_area:.0f} px^2",
                        passed=median_area >= min_area,
                        note=f"n={len(areas)} visible annotations",
                    )
                )

    passed = all(c.passed for c in checks)
    return CameraAuditReport(
        camera_id=camera_id,
        video_path=str(video_path),
        video_sha256=sha256_file(video_path),
        audited_at=iso_now(),
        width=width,
        height=height,
        fps=fps,
        sampled_frames=len(laplacian_vars),
        median_laplacian_var=median_lap,
        blur_rejection_rate=blur_rate,
        mean_brightness=mean_brightness,
        checks=tuple(checks),
        passed=passed,
    )


def render_markdown_report(report: CameraAuditReport) -> str:
    verdict = "PASS" if report.passed else "FAIL — Reposition camera or narrow task scope"
    lines = [
        f"# Camera Feasibility Audit — `{report.camera_id}`",
        "",
        f"- **Verdict:** **{verdict}**",
        f"- **Audited at:** {report.audited_at}",
        f"- **Clip:** `{report.video_path}` (`sha256:{report.video_sha256[:16]}...`)",
        f"- **Sampled frames:** {report.sampled_frames} "
        f"(mean brightness: {report.mean_brightness:.1f}/255)",
        "",
        "| Check | Measured | Threshold | Result | Notes |",
        "|---|---|---|---|---|",
    ]
    for check in report.checks:
        status = "PASS" if check.passed else "FAIL"
        lines.append(
            f"| `{check.name}` | {check.measured} | {check.threshold} "
            f"| **{status}** | {check.note} |"
        )
    return "\n".join(lines) + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Stage 3 numeric camera feasibility audit")
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--camera-id", required=True)
    parser.add_argument("--sample-fps", type=float, default=1.0)
    parser.add_argument("--max-samples", type=int, default=120)
    parser.add_argument("--annotations", type=Path, default=None)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--md-out", type=Path, default=None)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = audit_video(
        video_path=args.video,
        camera_id=args.camera_id,
        sample_fps=args.sample_fps,
        max_samples=args.max_samples,
        sample_annotations=args.annotations,
    )
    payload: dict[str, Any] = asdict(report)
    if args.json_out is not None:
        write_json(args.json_out, payload)
    if args.md_out is not None:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(render_markdown_report(report), encoding="utf-8")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
