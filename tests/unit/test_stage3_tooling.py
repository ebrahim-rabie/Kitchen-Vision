import csv
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from training.camera_audit import audit_video, render_markdown_report
from training.dataset import prepare_annotations, read_annotations, write_prepared_dataset
from training.extract_frames import extract_deduplicated_frames
from training.iaa import (
    cohens_kappa,
    evaluate_double_labeled_csv,
    krippendorffs_alpha_nominal,
)
from training.import_annotations import import_cvat_xml, import_label_studio, write_manifest_csv
from training.validate_dataset import validate_prepared_dataset


def _write_test_video(
    path: Path,
    width: int,
    height: int,
    fps: float,
    frames: list[np.ndarray],
) -> Path:
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")  # type: ignore[attr-defined]
    writer = cv2.VideoWriter(str(path), fourcc, fps, (width, height))
    assert writer.isOpened()
    for frame in frames:
        writer.write(frame)
    writer.release()
    return path


def _sharp_checkerboard(width: int, height: int, offset: int = 0) -> np.ndarray:
    yy, xx = np.indices((height, width))
    pattern = (((xx + offset) // 16) + ((yy + offset) // 16)) % 2
    img = np.where(pattern == 0, 30, 225).astype(np.uint8)
    return np.stack([img, img, img], axis=-1)


def test_camera_audit_passes_sharp_hd_and_fails_blurry_sd(tmp_path: Path) -> None:
    hd_frames = [_sharp_checkerboard(1280, 720, offset=i * 4) for i in range(15)]
    hd_path = _write_test_video(tmp_path / "hd.avi", 1280, 720, 15.0, hd_frames)
    report_ok = audit_video(hd_path, "cam-hd-01", sample_fps=5.0)
    assert report_ok.passed is True
    assert "PASS" in render_markdown_report(report_ok)

    sd_frames = [np.full((480, 640, 3), 128, dtype=np.uint8) for _ in range(10)]
    sd_path = _write_test_video(tmp_path / "sd.avi", 640, 480, 10.0, sd_frames)
    report_bad = audit_video(sd_path, "cam-sd-01", sample_fps=5.0)
    assert report_bad.passed is False
    failed_names = {c.name for c in report_bad.checks if not c.passed}
    assert {"resolution", "fps", "focus_sharpness", "motion_blur_rate"} <= failed_names


def test_extract_deduplicated_frames_drops_identical_frames(tmp_path: Path) -> None:
    f1 = _sharp_checkerboard(320, 180, offset=0)
    f2 = np.full((180, 320, 3), 200, dtype=np.uint8)
    # 3 identical f1 frames followed by 2 identical f2 frames -> should write 2 unique frames
    video = _write_test_video(tmp_path / "clip.avi", 320, 180, 5.0, [f1, f1, f1, f2, f2])

    summary = extract_deduplicated_frames(
        video_path=video,
        output_dir=tmp_path / "extracted",
        camera_id="cam-pilot-01",
        fps=5.0,
        min_diff=0.05,
    )
    assert summary.frames_sampled == 5
    assert summary.frames_written == 2
    assert summary.duplicates_dropped == 3
    assert Path(summary.manifest_path).is_file()


def test_iaa_metrics_and_csv_evaluation(tmp_path: Path) -> None:
    assert cohens_kappa(["present", "absent", "present"], ["present", "absent", "present"]) == 1.0
    assert (
        krippendorffs_alpha_nominal([["present", "present"], ["absent", "absent"]]) == 1.0
    )

    a_csv = tmp_path / "a.csv"
    b_csv = tmp_path / "b.csv"
    header = ["clip_id", "frame_id", "item", "state", "visibility"]
    rows_a = [
        ["c1", "f1", "gloves", "present", "visible"],
        ["c1", "f2", "gloves", "absent", "visible"],
        ["c1", "f3", "gloves", "present", "visible"],
        ["c1", "f4", "hair_cover", "present", "visible"],
        ["c1", "f5", "hair_cover", "absent", "visible"],
    ]
    rows_b = [
        ["c1", "f1", "gloves", "present", "visible"],
        ["c1", "f2", "gloves", "absent", "visible"],
        ["c1", "f3", "gloves", "present", "visible"],
        ["c1", "f4", "hair_cover", "present", "visible"],
        ["c1", "f5", "hair_cover", "not_assessable", "occluded"],
    ]
    for path, rows in ((a_csv, rows_a), (b_csv, rows_b)):
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)

    report = evaluate_double_labeled_csv(a_csv, b_csv, min_kappa=0.6, min_alpha=0.6)
    assert report.matched_items == 5
    assert len(report.disagreements) == 1
    assert report.disagreements[0].key == "c1:f5:hair_cover"
    assert report.per_item_kappa["gloves"] == 1.0


def test_import_label_studio_and_cvat_and_reject_occluded_absent(tmp_path: Path) -> None:
    ls_file = tmp_path / "ls.json"
    ls_file.write_text(
        json.dumps(
            [
                {
                    "id": 1,
                    "data": {"image": "frames/c1/f1.jpg", "clip_id": "c1", "frame_id": "f1"},
                    "annotations": [
                        {
                            "result": [
                                {
                                    "type": "rectanglelabels",
                                    "original_width": 1000,
                                    "original_height": 500,
                                    "value": {
                                        "x": 10,
                                        "y": 20,
                                        "width": 20,
                                        "height": 20,
                                        "rectanglelabels": ["gloves"],
                                    },
                                    "meta": {"state": "present", "visibility": "visible"},
                                }
                            ]
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    ls_rows = import_label_studio(ls_file)
    assert len(ls_rows) == 1
    assert ls_rows[0]["item"] == "gloves"
    assert ls_rows[0]["bbox_x1"] == "100.00"
    assert ls_rows[0]["bbox_x2"] == "300.00"

    cvat_file = tmp_path / "cvat.xml"
    cvat_file.write_text(
        """<annotations>
          <image name="frames/c2/f2.jpg" clip_id="c2" frame_id="f2">
            <box label="mask" xtl="10" ytl="10" xbr="60" ybr="60">
              <attribute name="state">absent</attribute>
              <attribute name="visibility">occluded</attribute>
            </box>
          </image>
        </annotations>""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="cannot mark item=mask as 'absent'"):
        import_cvat_xml(cvat_file, auto_coerce_occluded=False)

    coerced = import_cvat_xml(cvat_file, auto_coerce_occluded=True)
    assert coerced[0]["state"] == "not_assessable"


def test_validate_prepared_dataset_detects_clean_and_leaked_splits(tmp_path: Path) -> None:
    raw_csv = tmp_path / "raw.csv"
    rows = []
    for idx in range(6):
        img_path = tmp_path / f"img_{idx}.png"
        img_path.write_bytes(b"fake")
        rows.append(
            {
                "clip_id": f"clip-{idx:02d}",
                "frame_id": "f0",
                "image_path": str(img_path),
                "item": "gloves",
                "state": "present" if idx % 2 == 0 else "absent",
                "visibility": "visible",
                "bbox_x1": "0",
                "bbox_y1": "0",
                "bbox_x2": "50",
                "bbox_y2": "50",
            }
        )
    write_manifest_csv(rows, raw_csv)
    prepared = prepare_annotations(
        read_annotations(raw_csv), seed=42, ratios={"train": 0.6, "val": 0.2, "test": 0.2}
    )
    out = write_prepared_dataset(
        prepared,
        tmp_path / "dataset",
        {"source_authorization": "client-auth-2026-01"},
    )
    report = validate_prepared_dataset(out["manifest"], min_per_state=1)
    assert report.passed is True
    assert report.leaked_clips == ()

    # Introduce clip leakage into manifest and confirm validator catches it
    manifest_text = Path(out["manifest"]).read_text(encoding="utf-8")
    lines = manifest_text.strip().splitlines()
    leaked_line = lines[1].rsplit(",", 1)[0] + (",val" if lines[1].endswith(",train") else ",train")
    Path(out["manifest"]).write_text("\n".join(lines + [leaked_line]) + "\n", encoding="utf-8")
    leaked_report = validate_prepared_dataset(out["manifest"], min_per_state=1)
    assert leaked_report.passed is False
    assert len(leaked_report.leaked_clips) == 1
