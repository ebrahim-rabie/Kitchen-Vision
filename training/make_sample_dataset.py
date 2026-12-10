import argparse
import csv
from pathlib import Path

from training.labels import ANNOTATION_COLUMNS, ITEMS


def generate_sample_dataset(output_dir: Path, clips: int = 20, per_clip: int = 3) -> Path:
    import cv2
    import numpy as np

    images_dir = output_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    palette = {
        "present": (40, 190, 70),
        "absent": (40, 70, 190),
    }
    rng = np.random.default_rng(7)
    rows: list[dict[str, str]] = []
    for clip_index in range(clips):
        clip_id = f"clip-{clip_index:02d}"
        for frame_index in range(per_clip):
            for item_index, item in enumerate(ITEMS):
                state = "present" if (clip_index + frame_index + item_index) % 2 == 0 else "absent"
                base = palette[state]
                noise = rng.integers(-8, 9, size=3)
                color = tuple(
                    int(min(255, max(0, channel + int(delta))))
                    for channel, delta in zip(base, noise, strict=True)
                )
                image = np.zeros((64, 64, 3), dtype=np.uint8)
                image[:] = color
                name = f"{clip_id}-{frame_index:02d}-{item}.png"
                cv2.imwrite(str(images_dir / name), image)
                rows.append(
                    {
                        "clip_id": clip_id,
                        "frame_id": f"{frame_index:02d}",
                        "image_path": str(Path("images") / name),
                        "item": item,
                        "state": state,
                        "visibility": "visible",
                        "bbox_x1": "4",
                        "bbox_y1": "4",
                        "bbox_x2": "60",
                        "bbox_y2": "60",
                    }
                )
    manifest_path = output_dir / "manifest.csv"
    with manifest_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(ANNOTATION_COLUMNS))
        writer.writeheader()
        writer.writerows(rows)
    return manifest_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate a tiny synthetic training dataset")
    parser.add_argument("--output", type=Path, default=Path("data/sample_dataset"))
    parser.add_argument("--clips", type=int, default=20)
    parser.add_argument("--per-clip", type=int, default=3)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    manifest_path = generate_sample_dataset(args.output, args.clips, args.per_clip)
    print(f"Wrote {manifest_path}")


if __name__ == "__main__":
    main()
