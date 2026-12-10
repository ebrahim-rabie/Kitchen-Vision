import json
from datetime import datetime, timezone

import httpx
import pytest

from worker.health import CameraHealthDraft
from worker.logic.count_events import CountEventDraft
from worker.logic.ppe_state_machine import ComplianceEventDraft
from worker.publisher.http import ApiPublishError, HttpPublisher


def _compliance_event() -> ComplianceEventDraft:
    return ComplianceEventDraft(
        camera_id="cam-pilot-01",
        track_id="person-1",
        item="gloves",
        status="violation",
        occurred_at=datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
        confidence=0.91,
        model_version="mock-person-ppe-v1",
        config_version="rules-v1",
        idempotency_key="compliance-1",
    )


def _count_event() -> CountEventDraft:
    return CountEventDraft(
        camera_id="cam-pilot-01",
        track_id="cup-1",
        class_name="cup",
        mode="line_crossing",
        direction="positive",
        occurred_at=datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
        confidence=0.9,
        model_version="mock-utensil-v1",
        config_version="rules-v1",
        idempotency_key="count-1",
    )


def test_http_publisher_flush_sends_batches() -> None:
    calls: list[tuple[str, list[dict[str, object]]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append((request.url.path, payload))
        return httpx.Response(200, json={"accepted": len(payload), "duplicates": 0})

    publisher = HttpPublisher(transport=httpx.MockTransport(handler))
    publisher.publish_compliance(_compliance_event())
    publisher.publish_count(_count_event())
    result = publisher.flush()
    publisher.close()

    assert result == {"accepted": 2, "duplicates": 0}
    assert [path for path, _ in calls] == [
        "/api/v1/ingest/compliance-events",
        "/api/v1/ingest/count-events",
    ]
    assert calls[0][1][0]["idempotency_key"] == "compliance-1"
    assert isinstance(calls[0][1][0]["occurred_at"], str)
    assert calls[1][1][0]["idempotency_key"] == "count-1"


def test_http_publisher_reports_unreachable_api() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    publisher = HttpPublisher(transport=httpx.MockTransport(handler))
    publisher.publish_compliance(_compliance_event())
    with pytest.raises(ApiPublishError, match="Kitchen Vision API is not reachable"):
        publisher.flush()
    publisher.close()


def test_http_publisher_flushes_health_events() -> None:
    calls: list[tuple[str, list[dict[str, object]]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append((request.url.path, payload))
        return httpx.Response(200, json={"accepted": len(payload), "duplicates": 0})

    publisher = HttpPublisher(transport=httpx.MockTransport(handler))
    publisher.publish_health(
        CameraHealthDraft(
            camera_id="cam-pilot-01",
            state="online",
            occurred_at=datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
            reason="frame received",
        )
    )
    result = publisher.flush()
    publisher.close()

    assert result == {"accepted": 1, "duplicates": 0}
    assert calls[0][0] == "/api/v1/ingest/camera-health"
    assert calls[0][1][0]["state"] == "online"
