from datetime import datetime, timedelta, timezone

from worker.logic.count_events import CountEventDraft
from worker.logic.zone_counter import Point, ZoneCounter, point_in_polygon

POLYGON = (Point(0.0, 0.0), Point(10.0, 0.0), Point(10.0, 10.0), Point(0.0, 10.0))


def test_point_in_polygon() -> None:
    assert point_in_polygon(Point(5.0, 5.0), POLYGON) is True
    assert point_in_polygon(Point(15.0, 5.0), POLYGON) is False


def test_zone_entry_counts_once_after_dwell() -> None:
    counter = ZoneCounter(POLYGON, dwell_seconds=1.0)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def update(x: float, seconds: int) -> CountEventDraft | None:
        return counter.update(
            "cam", "cup-1", "cup", (x - 2.0, 4.0, x + 2.0, 6.0),
            start + timedelta(seconds=seconds), 0.9, "m1", "r1"
        )

    assert update(-5.0, 0) is None
    assert update(5.0, 1) is None
    event = update(5.0, 2)
    assert event is not None
    assert event.mode == "zone_entry"
    assert update(5.0, 3) is None


def test_occupancy_snapshot_uses_distinct_tracks() -> None:
    counter = ZoneCounter(POLYGON, bucket_seconds=900)
    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    event = counter.snapshot(
        "cam", "plate", timestamp, ["p1", "p2"], 0.8, "m1", "r1"
    )
    assert event.mode == "zone_occupancy"
    assert event.count == 2
