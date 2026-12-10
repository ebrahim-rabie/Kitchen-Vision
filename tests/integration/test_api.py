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
REVIEWER_HEADERS = {"X-API-Key": "dev-key", "X-Role": "reviewer"}
ADMIN_HEADERS = {"X-API-Key": "dev-key", "X-Role": "admin"}


def test_health_endpoints(client: TestClient) -> None:
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/health/ready").json() == {"status": "ready"}


def test_requires_api_key(client: TestClient) -> None:
    assert client.get("/api/v1/cameras").status_code == 401


def test_cameras_and_events(client: TestClient) -> None:
    cameras = client.get("/api/v1/cameras", headers=HEADERS)
    assert cameras.status_code == 200
    assert cameras.json()["items"][0]["id"] == "cam-pilot-01"

    events = client.get("/api/v1/events", headers=HEADERS)
    assert events.status_code == 200
    assert events.json()["total"] >= 4

    violations = client.get("/api/v1/events?status=violation", headers=HEADERS)
    assert all(row["status"] == "violation" for row in violations.json()["items"])


def test_review_event(client: TestClient) -> None:
    events = client.get("/api/v1/events?status=violation", headers=HEADERS).json()["items"]
    event_id = events[0]["id"]
    response = client.post(
        f"/api/v1/events/{event_id}/review",
        headers=REVIEWER_HEADERS,
        json={"reviewer": "alice", "disposition": "correct", "reason": "verified"},
    )
    assert response.status_code == 200
    assert response.json()["review_state"] == "reviewed"


def test_counts_and_export(client: TestClient) -> None:
    counts = client.get("/api/v1/counts/summary", headers=HEADERS)
    assert counts.status_code == 200
    assert len(counts.json()) == 3

    export = client.get("/api/v1/exports/events.csv", headers=HEADERS)
    assert export.status_code == 200
    assert "camera_id" in export.text


def test_report_schedule_crud(client: TestClient) -> None:
    created = client.post(
        "/api/v1/report-schedules",
        headers=ADMIN_HEADERS,
        json={
            "id": "daily-summary",
            "owner": "ops",
            "recipient_ref": "KV_REPORT_RECIPIENTS",
            "recurrence": "daily@08:00",
            "timezone": "UTC",
            "filters": {"camera_id": "cam-pilot-01", "status": "violation"},
        },
    )
    assert created.status_code == 201
    assert '"camera_id": "cam-pilot-01"' in created.json()["filters_json"]

    duplicate = client.post(
        "/api/v1/report-schedules",
        headers=ADMIN_HEADERS,
        json={
            "id": "daily-summary",
            "owner": "ops",
            "recipient_ref": "KV_REPORT_RECIPIENTS",
            "recurrence": "daily@08:00",
        },
    )
    assert duplicate.status_code == 409

    patched = client.patch(
        "/api/v1/report-schedules/daily-summary",
        headers=ADMIN_HEADERS,
        json={
            "enabled": False,
            "recurrence": "weekly@09:00",
            "timezone": "Africa/Cairo",
            "filters": {"item": "gloves"},
        },
    )
    assert patched.status_code == 200
    body = patched.json()
    assert body["enabled"] is False
    assert body["recurrence"] == "weekly@09:00"
    assert body["timezone"] == "Africa/Cairo"
    assert '"item": "gloves"' in body["filters_json"]


def test_sites_cameras_configs_and_request_id(client: TestClient) -> None:
    sites = client.get("/api/v1/sites", headers={**HEADERS, "X-Request-ID": "req-123"})
    assert sites.status_code == 200
    assert sites.headers["X-Request-ID"] == "req-123"
    site_id = sites.json()[0]["id"]

    forbidden = client.post(
        "/api/v1/cameras",
        headers=HEADERS,
        json={"id": "cam-pilot-02", "site_id": site_id, "name": "Dish pit"},
    )
    assert forbidden.status_code == 403

    created = client.post(
        "/api/v1/cameras",
        headers=ADMIN_HEADERS,
        json={
            "id": "cam-pilot-02",
            "site_id": site_id,
            "name": "Dish pit",
            "rtsp_secret_ref": "KV_CAM_PILOT_02_RTSP",
            "resolution": "1280x720",
            "fps": 15.0,
        },
    )
    assert created.status_code == 201
    assert created.json()["id"] == "cam-pilot-02"

    updated = client.patch(
        "/api/v1/cameras/cam-pilot-02",
        headers=ADMIN_HEADERS,
        json={"active": False, "name": "Dish pit north"},
    )
    assert updated.status_code == 200
    assert updated.json()["active"] is False
    assert updated.json()["name"] == "Dish pit north"

    cfg1 = client.post(
        "/api/v1/cameras/cam-pilot-02/configs",
        headers=ADMIN_HEADERS,
        json={"version": "rules-v2", "rules": {"counting": {"plate": {"mode": "zone_entry"}}}},
    )
    assert cfg1.status_code == 201
    assert cfg1.json()["active"] is True

    cfg2 = client.post(
        "/api/v1/cameras/cam-pilot-02/configs",
        headers=ADMIN_HEADERS,
        json={"version": "rules-v3", "rules": {"counting": {"plate": {"mode": "disabled"}}}},
    )
    assert cfg2.status_code == 201
    configs = client.get("/api/v1/cameras/cam-pilot-02/configs", headers=HEADERS).json()
    assert len(configs) == 2
    assert sum(1 for row in configs if row["active"]) == 1


def test_counts_series_rebucketing_and_validation(client: TestClient) -> None:
    series = client.get("/api/v1/counts/series?bucket=1d", headers=HEADERS)
    assert series.status_code == 200
    cups = [row for row in series.json() if row["class_name"] == "cup"]
    assert sum(row["count"] for row in cups) == 2

    invalid = client.get("/api/v1/counts/series?bucket=bad", headers=HEADERS)
    assert invalid.status_code == 422
