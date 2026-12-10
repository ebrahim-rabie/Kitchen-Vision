import json
import os
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

DB_PATH = Path("test_kitchen_vision.db")


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> object:
    os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
    if DB_PATH.exists():
        DB_PATH.unlink()

    from api.app import app
    from api.auth.security import login_rate_limiter
    from api.config import settings
    from api.db.session import engine

    evidence_dir = tmp_path_factory.mktemp("analyze_snapshots")
    old_evidence_dir = settings.EVIDENCE_DIR
    settings.EVIDENCE_DIR = str(evidence_dir)
    login_rate_limiter.reset()

    with TestClient(app) as test_client:
        yield test_client
    settings.EVIDENCE_DIR = old_evidence_dir
    engine.dispose()
    if DB_PATH.exists():
        DB_PATH.unlink()


ADMIN_HEADERS = {"X-API-Key": "dev-key", "X-Role": "admin"}


def _make_sample_image_bytes() -> bytes:
    img = np.full((720, 1280, 3), 240, dtype=np.uint8)
    cv2.circle(img, (320, 360), 90, (40, 40, 40), 6)
    cv2.circle(img, (720, 360), 40, (60, 60, 180), 5)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return bytes(buf.tobytes())


def _make_sample_video_bytes(tmp_path: Path) -> bytes:
    path = tmp_path / "sample_upload.avi"
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")  # type: ignore[attr-defined]
    writer = cv2.VideoWriter(str(path), fourcc, 15.0, (640, 360))
    assert writer.isOpened()
    for i in range(10):
        frame = np.full((360, 640, 3), 230, dtype=np.uint8)
        cv2.circle(frame, (320, 120 + i * 15), 35, (30, 30, 30), 4)
        writer.write(frame)
    writer.release()
    return path.read_bytes()


def test_analyze_uploaded_image_and_preview(client: TestClient) -> None:
    png_bytes = _make_sample_image_bytes()
    res = client.post(
        "/api/v1/analyze/media",
        headers=ADMIN_HEADERS,
        data={"camera_id": "cam-pilot-01", "persist": "true"},
        files={"file": ("kitchen_frame.png", png_bytes, "image/png")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["media_type"] == "image"
    assert body["width"] == 1280
    assert body["height"] == 720
    assert body["frames_processed"] == 1
    assert body["annotated_preview_url"]

    preview = client.get(body["annotated_preview_url"])
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "image/jpeg"
    assert len(preview.content) > 100


def test_analyze_uploaded_video_and_rbac_and_validation(
    client: TestClient, tmp_path: Path
) -> None:
    avi_bytes = _make_sample_video_bytes(tmp_path)
    res = client.post(
        "/api/v1/analyze/media",
        headers=ADMIN_HEADERS,
        data={"camera_id": "cam-pilot-01", "sample_fps": "5.0", "persist": "true"},
        files={"file": ("clip.avi", avi_bytes, "video/x-msvideo")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["media_type"] == "video"
    assert body["frames_processed"] >= 2
    assert body["annotated_preview_url"]
    assert body["annotated_video_url"]

    dl = client.get(body["annotated_video_url"])
    assert dl.status_code == 200
    assert dl.headers["content-type"] == "video/mp4"
    assert 'attachment; filename="annotated_clip.mp4"' in dl.headers["content-disposition"]
    assert len(dl.content) > 1000

    # Unsupported extension rejected
    bad = client.post(
        "/api/v1/analyze/media",
        headers=ADMIN_HEADERS,
        data={"camera_id": "cam-pilot-01", "persist": "false"},
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert bad.status_code == 422

    # Viewer JWT cannot persist=true, but can preview persist=false
    login = client.post(
        "/api/v1/auth/login", json={"username": "viewer", "password": "viewer123"}
    )
    viewer_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    png_bytes = _make_sample_image_bytes()
    forbidden = client.post(
        "/api/v1/analyze/media",
        headers=viewer_headers,
        data={"camera_id": "cam-pilot-01", "persist": "true"},
        files={"file": ("frame.png", png_bytes, "image/png")},
    )
    assert forbidden.status_code == 403

    preview_ok = client.post(
        "/api/v1/analyze/media",
        headers=viewer_headers,
        data={"camera_id": "cam-pilot-01", "persist": "false"},
        files={"file": ("frame.png", png_bytes, "image/png")},
    )
    assert preview_ok.status_code == 200


def test_analyze_video_live_ndjson_stream(client: TestClient, tmp_path: Path) -> None:
    avi_bytes = _make_sample_video_bytes(tmp_path)
    res = client.post(
        "/api/v1/analyze/stream",
        headers=ADMIN_HEADERS,
        data={"camera_id": "cam-pilot-01", "sample_fps": "5.0", "persist": "true"},
        files={"file": ("live_clip.avi", avi_bytes, "video/x-msvideo")},
    )
    assert res.status_code == 200
    assert "application/x-ndjson" in res.headers["content-type"]

    lines = [json.loads(line) for line in res.text.strip().splitlines() if line.strip()]
    frame_chunks = [c for c in lines if c["type"] == "frame"]
    complete_chunks = [c for c in lines if c["type"] == "complete"]
    assert len(frame_chunks) >= 2
    assert all(chunk["image_b64"] for chunk in frame_chunks)
    assert len(complete_chunks) == 1
    assert complete_chunks[0]["result"]["media_type"] == "video"
    assert complete_chunks[0]["result"]["frames_processed"] == len(frame_chunks)
    video_url = complete_chunks[0]["result"]["annotated_video_url"]
    assert video_url
    dl = client.get(video_url)
    assert dl.status_code == 200
    assert dl.headers["content-type"] == "video/mp4"
    assert 'attachment; filename="annotated_live_clip.mp4"' in dl.headers["content-disposition"]
    out_mp4 = tmp_path / "downloaded.mp4"
    out_mp4.write_bytes(dl.content)
    cap = cv2.VideoCapture(str(out_mp4))
    ok, frame = cap.read()
    cap.release()
    assert ok and frame is not None
