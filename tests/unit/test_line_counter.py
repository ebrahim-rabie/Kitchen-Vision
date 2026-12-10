from datetime import datetime, timedelta, timezone

from worker.logic.count_events import CountEventDraft
from worker.logic.line_counter import Line, LineCounter, Point


def test_positive_line_crossing_counts_once() -> None:
    counter = LineCounter(
        line=Line(Point(0.0, 0.0), Point(100.0, 0.0)),
        direction="positive",
        stability_seconds=0.5,
    )
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def update(y: float, seconds: int) -> CountEventDraft | None:
        return counter.update(
            "cam", "cup-1", "cup", (50.0, y - 5.0, 70.0, y + 5.0),
            start + timedelta(seconds=seconds), 0.9, "m1", "r1"
        )

    assert update(-20.0, 0) is None
    assert update(10.0, 1) is None
    event = update(12.0, 2)
    assert event is not None
    assert event.direction == "positive"
    assert event.mode == "line_crossing"
    assert update(14.0, 3) is None


def test_negative_crossing_is_ignored_when_only_positive_allowed() -> None:
    counter = LineCounter(
        line=Line(Point(0.0, 0.0), Point(100.0, 0.0)),
        direction="positive",
        stability_seconds=0.5,
    )
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def update(y: float, seconds: int) -> CountEventDraft | None:
        return counter.update(
            "cam", "plate-1", "plate", (80.0, y - 6.0, 100.0, y + 6.0),
            start + timedelta(seconds=seconds), 0.9, "m1", "r1"
        )

    assert update(20.0, 0) is None
    assert update(-10.0, 1) is None
    assert update(-12.0, 2) is None
