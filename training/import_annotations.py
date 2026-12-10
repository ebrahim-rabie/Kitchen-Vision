import argparse
import csv
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from training.labels import ANNOTATION_COLUMNS, ITEMS, STATES, VISIBILITIES


def _validate_and_normalize(
    item: str,
    state: str,
    visibility: str,
    auto_coerce_occluded: bool,
) -> tuple[str, str, str]:
    if item not in ITEMS:
        raise ValueError(f"Unsupported PPE item: {item}")
    if visibility not in VISIBILITIES:
        raise ValueError(f"Unsupported visibility: {visibility}")
    if state not in STATES:
        raise ValueError(f"Unsupported PPE state: {state}")
    if visibility in ("occluded", "too_small") and state == "absent":
        if auto_coerce_occluded:
            state = "not_assessable"
        else:
            raise ValueError(
                f"Invalid label: cannot mark item={item} as 'absent' when visibility={visibility}. "
                "Use 'not_assessable' per training/LABEL_GUIDE.md."
            )
    return item, state, visibility


def import_label_studio(
    source_path: Path,
    auto_coerce_occluded: bool = False,
) -> list[dict[str, str]]:
    tasks = json.loads(source_path.read_text(encoding="utf-8"))
    if not isinstance(tasks, list):
        raise ValueError("Label Studio export must be a JSON array of tasks")

    rows: list[dict[str, str]] = []
    for task in tasks:
        data: dict[str, Any] = task.get("data", {})
        image_path = str(data.get("image") or data.get("image_path") or "")
        clip_id = str(data.get("clip_id") or Path(image_path).parent.name or "clip-unknown")
        frame_id = str(data.get("frame_id") or Path(image_path).stem or str(task.get("id", "0")))
        for ann in task.get("annotations", []):
            for result in ann.get("result", []):
                if result.get("type") != "rectanglelabels":
                    continue
                val = result.get("value", {})
                orig_w = float(result.get("original_width", 100.0))
                orig_h = float(result.get("original_height", 100.0))
                x1 = (float(val["x"]) / 100.0) * orig_w
                y1 = (float(val["y"]) / 100.0) * orig_h
                x2 = x1 + (float(val["width"]) / 100.0) * orig_w
                y2 = y1 + (float(val["height"]) / 100.0) * orig_h

                labels = val.get("rectanglelabels") or []
                meta = result.get("meta") or {}
                item = str(meta.get("item") or (labels[0] if labels else ""))
                state = str(meta.get("state") or "not_assessable")
                visibility = str(meta.get("visibility") or "visible")
                item, state, visibility = _validate_and_normalize(
                    item, state, visibility, auto_coerce_occluded
                )
                rows.append(
                    {
                        "clip_id": clip_id,
                        "frame_id": frame_id,
                        "image_path": image_path,
                        "item": item,
                        "state": state,
                        "visibility": visibility,
                        "bbox_x1": f"{x1:.2f}",
                        "bbox_y1": f"{y1:.2f}",
                        "bbox_x2": f"{x2:.2f}",
                        "bbox_y2": f"{y2:.2f}",
                    }
                )
    if not rows:
        raise ValueError(f"No valid annotations found in Label Studio file: {source_path}")
    return rows


def import_cvat_xml(
    source_path: Path,
    auto_coerce_occluded: bool = False,
) -> list[dict[str, str]]:
    tree = ET.parse(source_path)
    root = tree.getroot()
    rows: list[dict[str, str]] = []

    for image_el in root.findall(".//image"):
        image_name = image_el.attrib.get("name", "")
        clip_id = image_el.attrib.get("clip_id") or Path(image_name).parent.name or "clip-unknown"
        frame_id = image_el.attrib.get("frame_id") or Path(image_name).stem
        for box in image_el.findall("box"):
            attrs = {
                attr.attrib.get("name", ""): (attr.text or "").strip()
                for attr in box.findall("attribute")
            }
            item = box.attrib.get("label", "")
            state = attrs.get("state", "not_assessable")
            visibility = attrs.get("visibility", "visible")
            item, state, visibility = _validate_and_normalize(
                item, state, visibility, auto_coerce_occluded
            )
            x1 = float(box.attrib["xtl"])
            y1 = float(box.attrib["ytl"])
            x2 = float(box.attrib["xbr"])
            y2 = float(box.attrib["ybr"])
            if x2 <= x1 or y2 <= y1:
                raise ValueError(f"Invalid CVAT box with non-positive area on {image_name}")
            rows.append(
                {
                    "clip_id": clip_id,
                    "frame_id": frame_id,
                    "image_path": image_name,
                    "item": item,
                    "state": state,
                    "visibility": visibility,
                    "bbox_x1": f"{x1:.2f}",
                    "bbox_y1": f"{y1:.2f}",
                    "bbox_x2": f"{x2:.2f}",
                    "bbox_y2": f"{y2:.2f}",
                }
            )
    if not rows:
        raise ValueError(f"No valid annotations found in CVAT XML file: {source_path}")
    return rows


def write_manifest_csv(rows: list[dict[str, str]], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(ANNOTATION_COLUMNS))
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return output_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Import Label Studio JSON or CVAT XML annotations to canonical manifest CSV"
    )
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--format", choices=("label_studio", "cvat"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--auto-coerce-occluded", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.format == "label_studio":
        rows = import_label_studio(args.input, args.auto_coerce_occluded)
    else:
        rows = import_cvat_xml(args.input, args.auto_coerce_occluded)
    out = write_manifest_csv(rows, args.output)
    print(json.dumps({"rows_imported": len(rows), "output": str(out)}, indent=2))


if __name__ == "__main__":
    main()
