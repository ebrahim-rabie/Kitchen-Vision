import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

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

    evidence_dir = tmp_path_factory.mktemp("snapshots")
    old_evidence_dir = settings.EVIDENCE_DIR
    settings.EVIDENCE_DIR = str(evidence_dir)
    login_rate_limiter.reset()

    with TestClient(app) as test_client:
        yield test_client
    settings.EVIDENCE_DIR = old_evidence_dir
    engine.dispose()
    if DB_PATH.exists():
        DB_PATH.unlink()


def _login(client: TestClient, username: str, password: str) -> dict[str, object]:
    res = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200
    return dict(res.json())


def test_jwt_login_and_rbac_enforcement(client: TestClient) -> None:
    bad = client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong"})
    assert bad.status_code == 401

    viewer = _login(client, "viewer", "viewer123")
    viewer_headers = {
        "Authorization": f"Bearer {viewer['access_token']}",
        "X-Role": "admin",  # must be ignored for JWT users
    }
    me = client.get("/api/v1/auth/me", headers=viewer_headers)
    assert me.status_code == 200
    assert me.json() == {"name": "viewer", "role": "viewer", "kind": "user"}

    # Viewer cannot escalate to admin or ingest
    assert client.get("/api/v1/audit", headers=viewer_headers).status_code == 403
    assert (
        client.post(
            "/api/v1/ingest/compliance-events", headers=viewer_headers, json=[]
        ).status_code
        == 403
    )

    admin = _login(client, "admin", "admin123")
    admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}
    audit = client.get("/api/v1/audit", headers=admin_headers)
    assert audit.status_code == 200
    assert any(row["action"] == "login" and row["actor"] == "admin" for row in audit.json())


def test_service_token_lifecycle_and_evidence_encryption_retention(client: TestClient) -> None:
    from api.config import settings
    from api.db.session import SessionLocal
    from api.services.evidence import LocalEncryptedEvidenceStore, purge_expired_evidence

    admin = _login(client, "admin", "admin123")
    admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}

    created = client.post(
        "/api/v1/auth/service-tokens",
        headers=admin_headers,
        json={"name": "worker-stage2", "scope": "ingest"},
    )
    assert created.status_code == 201
    token_id = created.json()["id"]
    raw_token = created.json()["token"]
    svc_headers = {"Authorization": f"Bearer {raw_token}"}

    # Service token can ingest compliance event and upload encrypted evidence
    ingest_res = client.post(
        "/api/v1/ingest/compliance-events",
        headers=svc_headers,
        json=[
            {
                "camera_id": "cam-pilot-01",
                "occurred_at": "2026-01-02T12:00:00Z",
                "track_id": "person-ev-1",
                "item": "gloves",
                "status": "violation",
                "confidence": 0.94,
                "model_version": "mock-person-ppe-v1",
                "config_version": "rules-v1",
                "idempotency_key": "stage2-evidence-event-1",
            }
        ],
    )
    assert ingest_res.status_code == 200

    sample_jpeg = b"\xff\xd8\xff\xe0stage2-fake-jpeg-bytes\xff\xd9"
    upload = client.post(
        "/api/v1/evidence",
        headers=svc_headers,
        data={"camera_id": "cam-pilot-01", "event_id": "stage2-evidence-event-1"},
        files={"file": ("violation.jpg", sample_jpeg, "image/jpeg")},
    )
    assert upload.status_code == 201
    opaque_key = upload.json()["opaque_key"]

    # Verify bytes are encrypted on disk (not plaintext JPEG)
    on_disk = (Path(settings.EVIDENCE_DIR) / f"{opaque_key}.bin").read_bytes()
    assert sample_jpeg not in on_disk

    # Viewer requests signed evidence URL and fetches decrypted content
    viewer = _login(client, "viewer", "viewer123")
    viewer_headers = {"Authorization": f"Bearer {viewer['access_token']}"}
    meta = client.get(f"/api/v1/evidence/{opaque_key}", headers=viewer_headers)
    assert meta.status_code == 200
    content_url = meta.json()["content_url"]

    # Tampered token rejected
    assert client.get(f"/api/v1/evidence/content/{opaque_key}?token=bad.sig").status_code == 401

    content = client.get(content_url)
    assert content.status_code == 200
    assert content.content == sample_jpeg
    assert content.headers["cache-control"] == "private, no-store"

    # Retention purge clears expired objects and deletes blob
    with SessionLocal() as session:
        purged = purge_expired_evidence(
            session,
            now=datetime.now(timezone.utc) + timedelta(days=31),
            store_backend=LocalEncryptedEvidenceStore(
                Path(settings.EVIDENCE_DIR), settings.JWT_SECRET
            ),
        )
    assert purged >= 1
    assert not (Path(settings.EVIDENCE_DIR) / f"{opaque_key}.bin").exists()

    # Revoke service token -> rejected with 401
    revoked = client.delete(f"/api/v1/auth/service-tokens/{token_id}", headers=admin_headers)
    assert revoked.status_code == 200
    assert revoked.json()["active"] is False
    assert (
        client.post("/api/v1/ingest/compliance-events", headers=svc_headers, json=[]).status_code
        == 401
    )
