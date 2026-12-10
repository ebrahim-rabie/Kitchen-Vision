from datetime import datetime, timedelta, timezone
from pathlib import Path

from worker.config import build_counters, load_camera_settings, load_rules_config
from worker.health import HealthMonitor
from worker.ingest.replay import SyntheticFrameSource
from worker.logic.line_counter import LineCounter
from worker.logic.ppe_state_machine import PPEStateMachine
from worker.logic.zone_counter import ZoneCounter
from worker.models.mock_models import MockPersonPPEModel
from worker.pipeline.frame_types import Frame, UtensilObservation
from worker.publisher.events import InMemoryPublisher
from worker.replay import ReplayEngine


class _ZoneUtensilModel:
    version = "zone-mock-v1"

    def __init__(self, start: datetime) -> None:
        self.start = start

    def predict(self, frame: Frame) -> list[UtensilObservation]:
        elapsed = (frame.timestamp - self.start).total_seconds()
        # Moves from outside (x=5) into polygon [(20,0),(80,0),(80,80),(20,80)] after 1s
        x = 5.0 if elapsed < 1.0 else 50.0
        return [
            UtensilObservation(
                track_id="cup-z1",
                class_name="cup",
                bbox=(x - 2.0, 38.0, x + 2.0, 42.0),
                confidence=0.92,
            ),
            UtensilObservation(
                track_id="plate-z1",
                class_name="plate",
                bbox=(48.0, 38.0, 52.0, 42.0),
                confidence=0.85,
            ),
        ]


def test_load_example_configs() -> None:
    rules = load_rules_config(Path("configs/rules.example.yaml"))
    assert rules.version == "rules-v1"
    assert rules.ppe["gloves"].region == "hands"
    assert rules.ppe["gloves"].min_region_pixels == 625.0
    assert rules.counting["cup"].mode == "line_crossing"
    assert rules.counting["plate_stack"].mode == "disabled"

    counters, modes = build_counters(rules)
    assert isinstance(counters["cup"], LineCounter)
    assert modes["plate_stack"] == "disabled"
    assert "plate_stack" not in counters

    cam = load_camera_settings(Path("configs/cameras.example.yaml"), "cam-pilot-01")
    assert cam is not None
    assert cam.ppe_fps == 5.0
    assert cam.utensil_fps == 10.0


def test_replay_with_zone_entry_and_occupancy_and_health(tmp_path: Path) -> None:
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(
        "\n".join(
            [
                "version: rules-zone-v1",
                "ppe:",
                "  required_items:",
                "    hair_cover:",
                "      region: head",
                "      min_region_pixels: 1200",
                "counting:",
                "  cup:",
                "    mode: zone_entry",
                "    polygon: [[20, 0], [80, 0], [80, 80], [20, 80]]",
                "    dwell_seconds: 1.0",
                "  plate:",
                "    mode: zone_occupancy",
                "    polygon: [[20, 0], [80, 0], [80, 80], [20, 80]]",
                "    bucket_seconds: 900",
            ]
        ),
        encoding="utf-8",
    )
    rules = load_rules_config(rules_file)
    counters, modes = build_counters(rules)
    assert isinstance(counters["cup"], ZoneCounter)
    assert isinstance(counters["plate"], ZoneCounter)

    start = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    source = SyntheticFrameSource("cam-pilot-01", start, duration_seconds=5.0, fps=5.0)
    publisher = InMemoryPublisher()
    engine = ReplayEngine(
        frame_source=source,
        person_model=MockPersonPPEModel(start),
        utensil_model=_ZoneUtensilModel(start),
        state_machine=PPEStateMachine(),
        line_counter=None,
        publisher=publisher,
        health_monitor=HealthMonitor(),
        config_version=rules.version,
        counters=counters,
        counting_modes=modes,
    )
    result = engine.run()

    assert result.frames_processed == 25
    assert any(e.class_name == "cup" and e.mode == "zone_entry" for e in result.count_events)
    assert any(
        e.class_name == "plate" and e.mode == "zone_occupancy" and e.count == 1
        for e in result.count_events
    )
    assert len(result.health_events) == 1
    assert result.health_events[0].state == "online"
    assert result.health_events[0].occurred_at == start
    assert publisher.health_events == result.health_events
    assert start + timedelta(seconds=1) > start
