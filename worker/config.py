from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

import yaml

from worker.logic.line_counter import Direction, Line, LineCounter, Point
from worker.logic.zone_counter import ZoneCounter

CountingModeConfig = Literal["line_crossing", "zone_entry", "zone_occupancy", "disabled"]


@dataclass(frozen=True)
class PPERule:
    region: str
    min_region_pixels: float = 0.0
    grace_seconds: float = 3.0
    cooldown_seconds: float = 30.0


@dataclass(frozen=True)
class CountingRule:
    mode: CountingModeConfig
    line: Line | None = None
    direction: Direction = "positive"
    stability_seconds: float = 0.5
    margin_px: float = 5.0
    polygon: tuple[Point, ...] | None = None
    dwell_seconds: float = 1.0
    bucket_seconds: int = 900


@dataclass(frozen=True)
class WorkerRulesConfig:
    version: str
    ppe: dict[str, PPERule]
    counting: dict[str, CountingRule]


@dataclass(frozen=True)
class CameraSettings:
    id: str
    name: str
    fps: float
    ppe_fps: float
    utensil_fps: float


def _parse_point(raw: Any) -> Point:
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise ValueError(f"Expected [x, y] point, got: {raw!r}")
    return Point(x=float(raw[0]), y=float(raw[1]))


def load_rules_config(path: Path) -> WorkerRulesConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"Rules config must be a mapping: {path}")

    version = str(raw.get("version", "rules-v1"))

    ppe_rules: dict[str, PPERule] = {}
    required_items = raw.get("ppe", {}).get("required_items", {}) or {}
    for item_name, item_cfg in required_items.items():
        if not isinstance(item_cfg, dict):
            raise ValueError(f"Invalid PPE rule for {item_name}")
        ppe_rules[str(item_name)] = PPERule(
            region=str(item_cfg.get("region", item_name)),
            min_region_pixels=float(item_cfg.get("min_region_pixels", 0.0)),
            grace_seconds=float(item_cfg.get("grace_seconds", 3.0)),
            cooldown_seconds=float(item_cfg.get("cooldown_seconds", 30.0)),
        )

    counting_rules: dict[str, CountingRule] = {}
    counting_cfg = raw.get("counting", {}) or {}
    for class_name, rule_cfg in counting_cfg.items():
        if not isinstance(rule_cfg, dict):
            raise ValueError(f"Invalid counting rule for {class_name}")
        mode_str = str(rule_cfg.get("mode", "disabled"))
        if mode_str not in ("line_crossing", "zone_entry", "zone_occupancy", "disabled"):
            raise ValueError(f"Unsupported counting mode for {class_name}: {mode_str}")
        mode = cast(CountingModeConfig, mode_str)

        line: Line | None = None
        polygon: tuple[Point, ...] | None = None
        if mode == "line_crossing":
            raw_line = rule_cfg.get("line")
            if not isinstance(raw_line, list) or len(raw_line) != 2:
                raise ValueError(f"line_crossing rule for {class_name} requires two points")
            line = Line(_parse_point(raw_line[0]), _parse_point(raw_line[1]))
        elif mode in ("zone_entry", "zone_occupancy"):
            raw_polygon = rule_cfg.get("polygon")
            if not isinstance(raw_polygon, list) or len(raw_polygon) < 3:
                raise ValueError(f"{mode} rule for {class_name} requires >= 3 polygon points")
            polygon = tuple(_parse_point(pt) for pt in raw_polygon)

        direction_str = str(rule_cfg.get("direction", "positive"))
        if direction_str not in ("positive", "negative", "both"):
            raise ValueError(f"Unsupported direction for {class_name}: {direction_str}")

        counting_rules[str(class_name)] = CountingRule(
            mode=mode,
            line=line,
            direction=cast(Direction, direction_str),
            stability_seconds=float(rule_cfg.get("stability_seconds", 0.5)),
            margin_px=float(rule_cfg.get("margin_px", 5.0)),
            polygon=polygon,
            dwell_seconds=float(rule_cfg.get("dwell_seconds", 1.0)),
            bucket_seconds=int(rule_cfg.get("bucket_seconds", 900)),
        )

    return WorkerRulesConfig(version=version, ppe=ppe_rules, counting=counting_rules)


def build_counters(
    config: WorkerRulesConfig,
) -> tuple[dict[str, LineCounter | ZoneCounter], dict[str, CountingModeConfig]]:
    counters: dict[str, LineCounter | ZoneCounter] = {}
    modes: dict[str, CountingModeConfig] = {}
    for class_name, rule in config.counting.items():
        modes[class_name] = rule.mode
        if rule.mode == "line_crossing" and rule.line is not None:
            counters[class_name] = LineCounter(
                line=rule.line,
                direction=rule.direction,
                stability_seconds=rule.stability_seconds,
                margin_px=rule.margin_px,
            )
        elif rule.mode in ("zone_entry", "zone_occupancy") and rule.polygon is not None:
            counters[class_name] = ZoneCounter(
                polygon=rule.polygon,
                dwell_seconds=rule.dwell_seconds,
                bucket_seconds=rule.bucket_seconds,
            )
    return counters, modes


def load_camera_settings(path: Path, camera_id: str) -> CameraSettings | None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cameras = raw.get("cameras", []) if isinstance(raw, dict) else []
    for entry in cameras:
        if isinstance(entry, dict) and str(entry.get("id")) == camera_id:
            fps = float(entry.get("fps", 5.0))
            sampling = entry.get("sampling", {}) or {}
            return CameraSettings(
                id=camera_id,
                name=str(entry.get("name", camera_id)),
                fps=fps,
                ppe_fps=float(sampling.get("ppe_fps", fps)),
                utensil_fps=float(sampling.get("utensil_fps", fps)),
            )
    return None
