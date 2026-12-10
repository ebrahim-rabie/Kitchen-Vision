import argparse
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from worker.config import build_counters, load_camera_settings, load_rules_config
from worker.health import HealthMonitor
from worker.ingest.replay import FrameSource, SyntheticFrameSource, VideoFrameSource
from worker.logic.line_counter import Line, LineCounter, Point
from worker.logic.ppe_state_machine import PPEStateMachine
from worker.models.mock_models import MockPersonPPEModel, MockUtensilModel
from worker.publisher.events import EventPublisher, JsonlPublisher, MultiPublisher
from worker.publisher.http import ApiPublishError, HttpPublisher
from worker.replay import ReplayEngine


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Replay kitchen vision data")
    parser.add_argument("--camera-id", default="cam-pilot-01")
    parser.add_argument("--duration", type=float, default=30.0)
    parser.add_argument("--fps", type=float, default=None)
    parser.add_argument("--video", type=Path, default=None)
    parser.add_argument("--cameras-config", type=Path, default=None)
    parser.add_argument("--rules-config", type=Path, default=None)
    parser.add_argument("--config-version", default=None)
    parser.add_argument("--output", type=Path, default=Path("data/events.jsonl"))
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--no-api", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    start = datetime.now(timezone.utc).replace(microsecond=0)

    fps = args.fps
    if fps is None and args.cameras_config is not None:
        cam_settings = load_camera_settings(args.cameras_config, args.camera_id)
        if cam_settings is not None:
            fps = cam_settings.ppe_fps
    effective_fps = fps if fps is not None else 5.0

    source: FrameSource
    if args.video is not None:
        source = VideoFrameSource(args.camera_id, args.video, fps=effective_fps)
    else:
        source = SyntheticFrameSource(args.camera_id, start, args.duration, effective_fps)

    person_model = MockPersonPPEModel(start)
    utensil_model = MockUtensilModel(start)

    config_version = args.config_version or "rules-v1"
    item_regions: dict[str, str] | None = None
    min_pixels: dict[str, float] | None = None
    counters = None
    counting_modes = None
    line_counter: LineCounter | None = LineCounter(
        line=Line(Point(0.0, 0.0), Point(100.0, 0.0)),
        direction="positive",
        stability_seconds=0.5,
    )
    grace_seconds = 3.0
    cooldown_seconds = 30.0

    if args.rules_config is not None:
        rules = load_rules_config(args.rules_config)
        config_version = args.config_version or rules.version
        if rules.ppe:
            item_regions = {item: rule.region for item, rule in rules.ppe.items()}
            min_pixels = {item: rule.min_region_pixels for item, rule in rules.ppe.items()}
            first_rule = next(iter(rules.ppe.values()))
            grace_seconds = first_rule.grace_seconds
            cooldown_seconds = first_rule.cooldown_seconds
        if rules.counting:
            counters, counting_modes = build_counters(rules)
            line_counter = None

    state_machine = PPEStateMachine(
        grace_seconds=grace_seconds,
        cooldown_seconds=cooldown_seconds,
    )
    http_publisher: HttpPublisher | None = None
    publishers: list[EventPublisher] = [JsonlPublisher(args.output)]
    if not args.no_api:
        http_publisher = HttpPublisher(args.api_url, args.api_key)
        publishers.append(http_publisher)
    publisher = MultiPublisher(publishers)
    health = HealthMonitor()
    engine = ReplayEngine(
        frame_source=source,
        person_model=person_model,
        utensil_model=utensil_model,
        state_machine=state_machine,
        line_counter=line_counter,
        publisher=publisher,
        health_monitor=health,
        config_version=config_version,
        item_regions=item_regions,
        min_pixels=min_pixels,
        counters=counters,
        counting_modes=counting_modes,
    )
    try:
        result = engine.run()
        api_result = publisher.flush()
    except ApiPublishError as exc:
        raise SystemExit(str(exc)) from exc
    finally:
        if http_publisher is not None:
            http_publisher.close()
    summary = {
        "frames_processed": result.frames_processed,
        "compliance_events": [asdict(event) for event in result.compliance_events],
        "count_events": [asdict(event) for event in result.count_events],
        "health_events": [asdict(event) for event in result.health_events],
        "camera_health": asdict(health.get(args.camera_id)),
        "output": str(args.output),
        "api_accepted": api_result["accepted"],
        "api_duplicates": api_result["duplicates"],
    }
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
