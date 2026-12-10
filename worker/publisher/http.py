import os
from dataclasses import asdict
from datetime import datetime
from typing import Any

import httpx

from worker.health import CameraHealthDraft
from worker.logic.count_events import CountEventDraft
from worker.logic.ppe_state_machine import ComplianceEventDraft
from worker.publisher.events import EventPublisher


class ApiPublishError(RuntimeError):
    pass


class HttpPublisher(EventPublisher):
    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        api_key: str | None = None,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        resolved_key = api_key or os.getenv("API_KEY") or "dev-key"
        self.client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"X-API-Key": resolved_key},
            transport=transport,
        )
        self.compliance_events: list[dict[str, Any]] = []
        self.count_events: list[dict[str, Any]] = []
        self.health_events: list[dict[str, Any]] = []

    def publish_compliance(self, event: ComplianceEventDraft) -> None:
        self.compliance_events.append(self._serialize(event))

    def publish_count(self, event: CountEventDraft) -> None:
        self.count_events.append(self._serialize(event))

    def publish_health(self, event: CameraHealthDraft) -> None:
        self.health_events.append(self._serialize(event))

    def flush(self) -> dict[str, int]:
        compliance = self._post("/api/v1/ingest/compliance-events", self.compliance_events)
        counts = self._post("/api/v1/ingest/count-events", self.count_events)
        health = self._post("/api/v1/ingest/camera-health", self.health_events)
        self.compliance_events.clear()
        self.count_events.clear()
        self.health_events.clear()
        return {
            "accepted": compliance["accepted"] + counts["accepted"] + health["accepted"],
            "duplicates": compliance["duplicates"] + counts["duplicates"] + health["duplicates"],
        }

    def close(self) -> None:
        self.client.close()

    def _post(self, path: str, payload: list[dict[str, Any]]) -> dict[str, int]:
        if not payload:
            return {"accepted": 0, "duplicates": 0}
        try:
            response = self.client.post(path, json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ApiPublishError(
                f"Kitchen Vision API is not reachable at {self.base_url}. "
                "Start it with: py -m uvicorn api.app:app --reload --port 8000"
            ) from exc
        data = response.json()
        return {
            "accepted": int(data.get("accepted", 0)),
            "duplicates": int(data.get("duplicates", 0)),
        }

    def _serialize(
        self, event: ComplianceEventDraft | CountEventDraft | CameraHealthDraft
    ) -> dict[str, Any]:
        return {
            key: value.isoformat() if isinstance(value, datetime) else value
            for key, value in asdict(event).items()
        }
