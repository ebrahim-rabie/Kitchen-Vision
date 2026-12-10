from datetime import datetime, timezone

from worker.health import HealthMonitor
from worker.ingest.replay import SyntheticFrameSource
from worker.logic.line_counter import Line, LineCounter, Point
from worker.logic.ppe_state_machine import PPEStateMachine
from worker.models.mock_models import MockPersonPPEModel, MockUtensilModel
from worker.publisher.events import InMemoryPublisher
from worker.replay import ReplayEngine


def test_synthetic_replay_emits_violation_and_positive_cup_count() -> None:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    source = SyntheticFrameSource("cam-pilot-01", start, duration_seconds=30.0, fps=5.0)
    publisher = InMemoryPublisher()
    engine = ReplayEngine(
        frame_source=source,
        person_model=MockPersonPPEModel(start),
        utensil_model=MockUtensilModel(start),
        state_machine=PPEStateMachine(),
        line_counter=LineCounter(
            line=Line(Point(0.0, 0.0), Point(100.0, 0.0)),
            direction="positive",
            stability_seconds=0.5,
        ),
        publisher=publisher,
        health_monitor=HealthMonitor(),
        config_version="rules-v1",
    )

    result = engine.run()

    assert result.frames_processed == 150
    assert any(
        event.item == "gloves" and event.status == "violation"
        for event in result.compliance_events
    )
    assert any(
        event.class_name == "cup" and event.direction == "positive"
        for event in result.count_events
    )
    assert not any(event.class_name == "plate" for event in result.count_events)
    assert publisher.compliance_events == result.compliance_events
