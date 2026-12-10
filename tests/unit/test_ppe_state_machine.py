from datetime import datetime, timedelta, timezone

from worker.logic.ppe_state_machine import PPEObservation, PPEStateMachine
from worker.pipeline.frame_types import PPEState


def make_observation(
    state: PPEState,
    timestamp: datetime,
    confidence: float = 0.9,
    visible: bool = True,
    pixel_ok: bool = True,
) -> PPEObservation:
    return PPEObservation(
        item="gloves",
        state=state,
        confidence=confidence,
        region_visible=visible,
        min_pixel_ok=pixel_ok,
        timestamp=timestamp,
    )


def test_present_becomes_compliant_after_evidence_window() -> None:
    machine = PPEStateMachine(min_evidence_seconds=2.0)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    assert machine.observe("cam", "p1", make_observation("present", start), "m1", "r1") is None
    event = machine.observe(
        "cam", "p1", make_observation("present", start + timedelta(seconds=2)), "m1", "r1"
    )
    assert event is not None
    assert event.status == "compliant"
    assert event.item == "gloves"


def test_absent_becomes_violation_after_grace_and_then_cooldowns() -> None:
    machine = PPEStateMachine(grace_seconds=3.0, cooldown_seconds=10.0)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    assert machine.observe("cam", "p2", make_observation("absent", start), "m1", "r1") is None
    assert machine.observe(
        "cam", "p2", make_observation("absent", start + timedelta(seconds=1)), "m1", "r1"
    ) is None
    event = machine.observe(
        "cam", "p2", make_observation("absent", start + timedelta(seconds=3)), "m1", "r1"
    )
    assert event is not None
    assert event.status == "violation"
    assert event.occurred_at == start
    assert machine.state_of("cam", "p2", "gloves") == "COOLDOWN"
    assert machine.observe(
        "cam", "p2", make_observation("absent", start + timedelta(seconds=4)), "m1", "r1"
    ) is None


def test_low_confidence_routes_to_unclear() -> None:
    machine = PPEStateMachine()
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    observation = make_observation("present", start, confidence=0.3)

    assert machine.observe("cam", "p3", observation, "m1", "r1") is None
    assert machine.state_of("cam", "p3", "gloves") == "UNCLEAR"


def test_occluded_region_routes_to_unclear() -> None:
    machine = PPEStateMachine()
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    observation = make_observation("absent", start, visible=False)

    assert machine.observe("cam", "p4", observation, "m1", "r1") is None
    assert machine.state_of("cam", "p4", "gloves") == "UNCLEAR"
