import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

DB_PATH = Path("test_kitchen_vision.db")


@pytest.fixture(scope="module")
def client() -> object:
    os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
    if DB_PATH.exists():
        DB_PATH.unlink()
    from api.app import app
    from api.db.session import engine

    with TestClient(app) as test_client:
        yield test_client
    engine.dispose()
    if DB_PATH.exists():
        DB_PATH.unlink()


HEADERS = {"X-API-Key": "dev-key"}


def test_ingest_compliance_event_is_idempotent(client: TestClient) -> None:
    before = client.get("/api/v1/events", headers=HEADERS).json()["total"]
    payload = {
        "camera_id": "cam-pilot-01",
        "occurred_at": "2026-01-01T10:00:00Z",
        "track_id": "person-1",
        "item": "gloves",
        "status": "violation",
        "confidence": 0.91,
        "model_version": "mock-person-ppe-v1",
        "config_version": "rules-v1",
        "idempotency_key": "ingest-compliance-1",
    }
    first = client.post(
        "/api/v1/ingest/compliance-events", headers=HEADERS, json=[payload]
    )
    assert first.json() == {"accepted": 1, "duplicates": 0}
    after = client.get("/api/v1/events", headers=HEADERS).json()["total"]
    assert after == before + 1

    second = client.post(
        "/api/v1/ingest/compliance-events", headers=HEADERS, json=[payload]
    )
    assert second.json() == {"accepted": 0, "duplicates": 1}
    assert client.get("/api/v1/events", headers=HEADERS).json()["total"] == after


def test_ingest_count_event_updates_summary_once(client: TestClient) -> None:
    def total_cups() -> int:
        rows = client.get(
            "/api/v1/counts/summary?class=cup", headers=HEADERS
        ).json()
        return sum(row["count"] for row in rows)

    before = total_cups()
    payload = {
        "camera_id": "cam-pilot-01",
        "occurred_at": "2026-01-01T10:00:12Z",
        "track_id": "cup-ingest-1",
        "class_name": "cup",
        "mode": "line_crossing",
        "direction": "positive",
        "count": 1,
        "confidence": 0.9,
        "model_version": "mock-utensil-v1",
        "config_version": "rules-v1",
        "idempotency_key": "ingest-count-1",
    }
    first = client.post("/api/v1/ingest/count-events", headers=HEADERS, json=[payload])
    assert first.json() == {"accepted": 1, "duplicates": 0}
    assert total_cups() == before + 1

    second = client.post("/api/v1/ingest/count-events", headers=HEADERS, json=[payload])
    assert second.json() == {"accepted": 0, "duplicates": 1}
    assert total_cups() == before + 1


def test_ingest_rejects_unknown_camera(client: TestClient) -> None:
    payload = {
        "camera_id": "missing-camera",
        "occurred_at": "2026-01-01T10:00:00Z",
        "track_id": "person-1",
        "item": "gloves",
        "status": "violation",
        "confidence": 0.91,
        "model_version": "mock-person-ppe-v1",
        "config_version": "rules-v1",
        "idempotency_key": "ingest-unknown-camera",
    }
    response = client.post(
        "/api/v1/ingest/compliance-events", headers=HEADERS, json=[payload]
    )
    assert response.status_code == 422


def test_ingest_unclear_event_and_15m_buckets_and_health(client: TestClient) -> None:
    unclear = client.post(
        "/api/v1/ingest/compliance-events",
        headers=HEADERS,
        json=[
            {
                "camera_id": "cam-pilot-01",
                "occurred_at": "2026-01-01T11:05:00Z",
                "track_id": "person-2",
                "item": "mask",
                "status": "unclear",
                "confidence": 0.41,
                "model_version": "mock-person-ppe-v1",
                "config_version": "rules-v1",
                "idempotency_key": "ingest-unclear-1",
            }
        ],
    )
    assert unclear.status_code == 200
    assert unclear.json() == {"accepted": 1, "duplicates": 0}

    counts = client.post(
        "/api/v1/ingest/count-events",
        headers=HEADERS,
        json=[
            {
                "camera_id": "cam-pilot-01",
                "occurred_at": "2026-01-01T11:02:10Z",
                "track_id": "plate-b1",
                "class_name": "plate",
                "mode": "line_crossing",
                "direction": "positive",
                "count": 1,
                "confidence": 0.9,
                "model_version": "mock-utensil-v1",
                "config_version": "rules-v1",
                "idempotency_key": "ingest-plate-b1",
            },
            {
                "camera_id": "cam-pilot-01",
                "occurred_at": "2026-01-01T11:14:50Z",
                "track_id": "plate-b2",
                "class_name": "plate",
                "mode": "line_crossing",
                "direction": "positive",
                "count": 1,
                "confidence": 0.5,
                "model_version": "mock-utensil-v1",
                "config_version": "rules-v1",
                "idempotency_key": "ingest-plate-b2",
            },
        ],
    )
    assert counts.status_code == 200
    assert counts.json() == {"accepted": 2, "duplicates": 0}
    buckets = client.get(
        "/api/v1/counts/summary?class=plate&from=2026-01-01T11:00:00Z&to=2026-01-01T11:15:00Z",
        headers=HEADERS,
    ).json()
    assert len(buckets) == 1
    assert buckets[0]["count"] == 2
    assert buckets[0]["uncertain_count"] == 1

    health = client.post(
        "/api/v1/ingest/camera-health",
        headers=HEADERS,
        json=[
            {
                "camera_id": "cam-pilot-01",
                "state": "degraded",
                "occurred_at": "2026-01-01T11:06:00Z",
                "reason": "stale frames dropped",
            }
        ],
    )
    assert health.status_code == 200
    assert health.json() == {"accepted": 1, "duplicates": 0}
    history = client.get("/api/v1/cameras/cam-pilot-01/health", headers=HEADERS).json()
    assert any(
        row["state"] == "degraded" and row["reason"] == "stale frames dropped"
        for row in history
    )

    bad_health = client.post(
        "/api/v1/ingest/camera-health",
        headers=HEADERS,
        json=[
            {
                "camera_id": "unknown-cam",
                "state": "offline",
                "occurred_at": "2026-01-01T11:06:00Z",
            }
        ],
    )
    assert bad_health.status_code == 422
