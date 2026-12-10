import os
from datetime import datetime, timezone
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


ADMIN_HEADERS = {"X-API-Key": "dev-key", "X-Role": "admin"}
VIEWER_HEADERS = {"X-API-Key": "dev-key"}


def test_model_release_promote_and_rollback_lifecycle(client: TestClient) -> None:
    r1 = client.post(
        "/api/v1/models",
        headers=ADMIN_HEADERS,
        json={
            "id": "ppe-v2",
            "task": "person_ppe",
            "version": "v2",
            "checksum": "sha256-v2",
            "metrics": {"precision": 0.94},
            "license": {"framework": "Apache-2.0"},
        },
    )
    assert r1.status_code == 201
    assert r1.json()["status"] == "candidate"

    # Cannot skip shadow gate directly to active
    skip = client.post(
        "/api/v1/models/ppe-v2/promote",
        headers=ADMIN_HEADERS,
        json={"target_status": "active"},
    )
    assert skip.status_code == 422

    # Promote candidate -> shadow -> active
    shadow = client.post(
        "/api/v1/models/ppe-v2/promote",
        headers=ADMIN_HEADERS,
        json={"target_status": "shadow"},
    )
    assert shadow.status_code == 200 and shadow.json()["status"] == "shadow"

    active_v2 = client.post(
        "/api/v1/models/ppe-v2/promote",
        headers=ADMIN_HEADERS,
        json={"target_status": "active"},
    )
    assert active_v2.status_code == 200 and active_v2.json()["status"] == "active"

    # Register v3, promote shadow -> active (supersedes v2), then rollback to v2
    assert (
        client.post(
            "/api/v1/models",
            headers=ADMIN_HEADERS,
            json={"id": "ppe-v3", "task": "person_ppe", "version": "v3", "checksum": "sha256-v3"},
        ).status_code
        == 201
    )
    client.post(
        "/api/v1/models/ppe-v3/promote",
        headers=ADMIN_HEADERS,
        json={"target_status": "shadow"},
    )
    client.post(
        "/api/v1/models/ppe-v3/promote",
        headers=ADMIN_HEADERS,
        json={"target_status": "active"},
    )
    rb = client.post("/api/v1/models/ppe-v2/rollback", headers=ADMIN_HEADERS)
    assert rb.status_code == 200 and rb.json()["status"] == "active"

    rows = client.get("/api/v1/models", headers=VIEWER_HEADERS).json()
    models = {row["id"]: row["status"] for row in rows}
    assert models["ppe-v2"] == "active"
    assert models["ppe-v3"] == "rolled_back"


def test_prometheus_metrics_and_scheduled_report_runner(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from api.db.session import SessionLocal
    from api.jobs.scheduler import InMemoryEmailSender, run_pending_schedules

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert 'kv_cameras_total{active="true"}' in metrics.text
    assert 'kv_compliance_events_total{status="violation"}' in metrics.text

    monkeypatch.setenv("KV_TEST_RECIPIENTS", "ops@example.com, qa@example.com")
    created = client.post(
        "/api/v1/report-schedules",
        headers=ADMIN_HEADERS,
        json={
            "id": "stage6-daily",
            "owner": "admin",
            "recipient_ref": "KV_TEST_RECIPIENTS",
            "recurrence": "daily@08:00",
            "timezone": "UTC",
            "filters": {"status": "violation"},
        },
    )
    assert created.status_code == 201

    sender = InMemoryEmailSender()
    now = datetime(2026, 1, 5, 8, 5, tzinfo=timezone.utc)
    with SessionLocal() as session:
        first = run_pending_schedules(db=session, now=now, sender=sender)
        second = run_pending_schedules(db=session, now=now, sender=sender)

    assert first == ["stage6-daily"]
    assert second == []  # Duplicate-send guard prevented resend
    assert len(sender.sent) == 1
    assert sender.sent[0].recipients == ("ops@example.com", "qa@example.com")
    assert "camera_id" in sender.sent[0].csv_attachment
