import argparse
import csv
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ExtractionSummary:
    clip_id: str
    camera_id: str
    frames_sampled: int
    frames_written: int
    duplicates_dropped: int
    manifest_path: str


def _thumbnail_signature(image: Any) -> Any:
    import cv2
    import numpy as np

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (32, 18), interpolation=cv2.INTER_AREA)
    return small.astype(np.float32) / 255.0


def extract_deduplicated_frames(
    video_path: Path,
    output_dir: Path,
    camera_id: str,
    clip_id: str | None = None,
    fps: float = 1.0,
    min_diff: float = 0.03,
    min_sharpness: float = 0.0,
    image_format: str = "jpg",
) -> ExtractionSummary:
    import cv2
    import numpy as np

    resolved_clip_id = clip_id or video_path.stem
    frames_dir = output_dir / "frames" / resolved_clip_id
    frames_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "extracted_frames.csv"

    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")

    source_fps = float(capture.get(cv2.CAP_PROP_FPS) or fps)
    stride = max(int(round(source_fps / fps)), 1) if fps > 0 else 1

    prev_sig: Any = None
    sampled = 0
    written = 0
    dropped = 0
    frame_idx = 0
    rows: list[dict[str, str]] = []

    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if frame_idx % stride == 0:
                sampled += 1
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
                sig = _thumbnail_signature(frame)
                is_dup = prev_sig is not None and float(np.mean(np.abs(sig - prev_sig))) < min_diff
                is_blurry = min_sharpness > 0.0 and sharpness < min_sharpness
                if is_dup or is_blurry:
                    dropped += 1
                else:
                    prev_sig = sig
                    timestamp_sec = float(capture.get(cv2.CAP_PROP_POS_MSEC)) / 1000.0
                    frame_id = f"{resolved_clip_id}-f{frame_idx:06d}"
                    out_file = frames_dir / f"{frame_id}.{image_format}"
                    if not cv2.imwrite(str(out_file), frame):
                        raise RuntimeError(f"Failed writing frame: {out_file}")
                    digest = hashlib.sha256(out_file.read_bytes()).hexdigest()
                    rows.append(
                        {
                            "clip_id": resolved_clip_id,
                            "camera_id": camera_id,
                            "frame_id": frame_id,
                            "frame_index": str(frame_idx),
                            "timestamp_sec": f"{timestamp_sec:.3f}",
                            "image_path": str(out_file.relative_to(output_dir)),
                            "sharpness": f"{sharpness:.2f}",
                            "sha256": digest,
                        }
                    )
                    written += 1
            frame_idx += 1
    finally:
        capture.release()

    fieldnames = [
        "clip_id",
        "camera_id",
        "frame_id",
        "frame_index",
        "timestamp_sec",
        "image_path",
        "sharpness",
        "sha256",
    ]
    write_header = not manifest_path.exists()
    with manifest_path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()
        for row in rows:
            writer.writerow(row)

    return ExtractionSummary(
        clip_id=resolved_clip_id,
        camera_id=camera_id,
        frames_sampled=sampled,
        frames_written=written,
        duplicates_dropped=dropped,
        manifest_path=str(manifest_path),
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract and deduplicate kitchen video frames for annotation"
    )
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--camera-id", required=True)
    parser.add_argument("--clip-id", default=None)
    parser.add_argument("--output", type=Path, default=Path("data/extracted"))
    parser.add_argument("--fps", type=float, default=1.0)
    parser.add_argument("--min-diff", type=float, default=0.03)
    parser.add_argument("--min-sharpness", type=float, default=0.0)
    parser.add_argument("--format", choices=("jpg", "png"), default="jpg")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    summary = extract_deduplicated_frames(
        video_path=args.video,
        output_dir=args.output,
        camera_id=args.camera_id,
        clip_id=args.clip_id,
        fps=args.fps,
        min_diff=args.min_diff,
        min_sharpness=args.min_sharpness,
        image_format=args.format,
    )
    print(json.dumps(summary.__dict__, indent=2))


if __name__ == "__main__":
    main()
