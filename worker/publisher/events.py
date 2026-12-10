import json
from dataclasses import asdict
from pathlib import Path
from typing import Protocol

from worker.health import CameraHealthDraft
from worker.logic.count_events import CountEventDraft
from worker.logic.ppe_state_machine import ComplianceEventDraft


class EventPublisher(Protocol):
    def publish_compliance(self, event: ComplianceEventDraft) -> None: ...

    def publish_count(self, event: CountEventDraft) -> None: ...

    def publish_health(self, event: CameraHealthDraft) -> None: ...

    def flush(self) -> dict[str, int]: ...


class InMemoryPublisher:
    def __init__(self) -> None:
        self.compliance_events: list[ComplianceEventDraft] = []
        self.count_events: list[CountEventDraft] = []
        self.health_events: list[CameraHealthDraft] = []

    def publish_compliance(self, event: ComplianceEventDraft) -> None:
        self.compliance_events.append(event)

    def publish_count(self, event: CountEventDraft) -> None:
        self.count_events.append(event)

    def publish_health(self, event: CameraHealthDraft) -> None:
        self.health_events.append(event)

    def flush(self) -> dict[str, int]:
        return {"accepted": 0, "duplicates": 0}


class JsonlPublisher:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def publish_compliance(self, event: ComplianceEventDraft) -> None:
        self._write("compliance_event", event)

    def publish_count(self, event: CountEventDraft) -> None:
        self._write("count_event", event)

    def publish_health(self, event: CameraHealthDraft) -> None:
        self._write("camera_health", event)

    def _write(
        self, kind: str, event: ComplianceEventDraft | CountEventDraft | CameraHealthDraft
    ) -> None:
        record = {"kind": kind, **asdict(event)}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, default=str) + "\n")

    def flush(self) -> dict[str, int]:
        return {"accepted": 0, "duplicates": 0}


class MultiPublisher:
    def __init__(self, publishers: list[EventPublisher]) -> None:
        self.publishers = publishers

    def publish_compliance(self, event: ComplianceEventDraft) -> None:
        for publisher in self.publishers:
            publisher.publish_compliance(event)

    def publish_count(self, event: CountEventDraft) -> None:
        for publisher in self.publishers:
            publisher.publish_count(event)

    def publish_health(self, event: CameraHealthDraft) -> None:
        for publisher in self.publishers:
            publisher.publish_health(event)

    def flush(self) -> dict[str, int]:
        result = {"accepted": 0, "duplicates": 0}
        for publisher in self.publishers:
            published = publisher.flush()
            result["accepted"] += published.get("accepted", 0)
            result["duplicates"] += published.get("duplicates", 0)
        return result
