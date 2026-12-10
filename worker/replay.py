from dataclasses import dataclass, field
from datetime import datetime, timedelta

from worker.config import CountingModeConfig
from worker.health import CameraHealthDraft, HealthMonitor
from worker.ingest.replay import FrameSource
from worker.logic.count_events import CountEventDraft
from worker.logic.line_counter import LineCounter, center_of
from worker.logic.ppe_state_machine import ComplianceEventDraft, PPEObservation, PPEStateMachine
from worker.logic.zone_counter import ZoneCounter, point_in_polygon
from worker.models.registry import PersonPPEModel, UtensilModel
from worker.pipeline.frame_types import PersonObservation, PPEPrediction
from worker.publisher.events import EventPublisher


@dataclass
class ReplayResult:
    frames_processed: int
    compliance_events: list[ComplianceEventDraft]
    count_events: list[CountEventDraft]
    health_events: list[CameraHealthDraft] = field(default_factory=list)


class ReplayEngine:
    def __init__(
        self,
        frame_source: FrameSource,
        person_model: PersonPPEModel,
        utensil_model: UtensilModel,
        state_machine: PPEStateMachine,
        line_counter: LineCounter | None,
        publisher: EventPublisher,
        health_monitor: HealthMonitor,
        config_version: str,
        item_regions: dict[str, str] | None = None,
        min_pixels: dict[str, float] | None = None,
        counters: dict[str, LineCounter | ZoneCounter] | None = None,
        counting_modes: dict[str, CountingModeConfig] | None = None,
    ) -> None:
        self.frame_source = frame_source
        self.person_model = person_model
        self.utensil_model = utensil_model
        self.state_machine = state_machine
        self.line_counter = line_counter
        self.counters = counters
        self.counting_modes = counting_modes or {}
        self.publisher = publisher
        self.health_monitor = health_monitor
        self.config_version = config_version
        self.item_regions = item_regions or {
            "hair_cover": "head",
            "gloves": "hands",
            "mask": "head",
        }
        self.min_pixels = min_pixels or {
            "hair_cover": 1200.0,
            "gloves": 625.0,
            "mask": 1200.0,
        }

    def run(self) -> ReplayResult:
        compliance_events: list[ComplianceEventDraft] = []
        count_events: list[CountEventDraft] = []
        health_events: list[CameraHealthDraft] = []
        frames_processed = 0
        last_timestamp = None
        last_health_state = self.health_monitor.get(self.frame_source.camera_id).state
        emitted_occupancy_buckets: set[tuple[str, int]] = set()

        for frame in self.frame_source.frames():
            last_timestamp = frame.timestamp
            self.health_monitor.update(self.frame_source.camera_id, frame.timestamp)
            current_health = self.health_monitor.get(self.frame_source.camera_id)
            if current_health.state != last_health_state:
                health_draft = CameraHealthDraft(
                    camera_id=self.frame_source.camera_id,
                    state=current_health.state,
                    occurred_at=frame.timestamp,
                    reason="frame received",
                )
                self.publisher.publish_health(health_draft)
                health_events.append(health_draft)
                last_health_state = current_health.state

            people = self.person_model.predict(frame)
            utensils = self.utensil_model.predict(frame)

            for person in people:
                for item, prediction in person.ppe.items():
                    event = self._assess_ppe(
                        frame.camera_id, person, item, prediction, frame.timestamp
                    )
                    if event is not None:
                        self.publisher.publish_compliance(event)
                        compliance_events.append(event)

            occupancy_tracks: dict[str, list[tuple[str, float]]] = {}
            for utensil in utensils:
                if self.counters is not None:
                    mode = self.counting_modes.get(utensil.class_name, "disabled")
                    if mode == "disabled":
                        continue
                    counter = self.counters.get(utensil.class_name)
                    if counter is None:
                        continue
                    if mode == "zone_occupancy" and isinstance(counter, ZoneCounter):
                        if point_in_polygon(center_of(utensil.bbox), counter.polygon):
                            occupancy_tracks.setdefault(utensil.class_name, []).append(
                                (utensil.track_id, utensil.confidence)
                            )
                        continue
                    count_event = counter.update(
                        camera_id=frame.camera_id,
                        track_id=utensil.track_id,
                        class_name=utensil.class_name,
                        bbox=utensil.bbox,
                        timestamp=frame.timestamp,
                        confidence=utensil.confidence,
                        model_version=self.utensil_model.version,
                        config_version=self.config_version,
                    )
                else:
                    if utensil.class_name not in ("cup", "plate") or self.line_counter is None:
                        continue
                    count_event = self.line_counter.update(
                        camera_id=frame.camera_id,
                        track_id=utensil.track_id,
                        class_name=utensil.class_name,
                        bbox=utensil.bbox,
                        timestamp=frame.timestamp,
                        confidence=utensil.confidence,
                        model_version=self.utensil_model.version,
                        config_version=self.config_version,
                    )
                if count_event is not None:
                    self.publisher.publish_count(count_event)
                    count_events.append(count_event)

            if self.counters is not None:
                for class_name, entries in occupancy_tracks.items():
                    zone_counter = self.counters.get(class_name)
                    if not isinstance(zone_counter, ZoneCounter):
                        continue
                    bucket_id = int(frame.timestamp.timestamp()) // zone_counter.bucket_seconds
                    if (class_name, bucket_id) in emitted_occupancy_buckets:
                        continue
                    emitted_occupancy_buckets.add((class_name, bucket_id))
                    track_ids = [track_id for track_id, _ in entries]
                    avg_conf = sum(conf for _, conf in entries) / len(entries)
                    snapshot = zone_counter.snapshot(
                        camera_id=frame.camera_id,
                        class_name=class_name,
                        timestamp=frame.timestamp,
                        tracks=track_ids,
                        confidence=avg_conf,
                        model_version=self.utensil_model.version,
                        config_version=self.config_version,
                    )
                    self.publisher.publish_count(snapshot)
                    count_events.append(snapshot)

            frames_processed += 1

        if last_timestamp is not None:
            self.state_machine.expire(
                last_timestamp + timedelta(seconds=self.state_machine.max_stale_seconds + 1)
            )

        return ReplayResult(
            frames_processed=frames_processed,
            compliance_events=compliance_events,
            count_events=count_events,
            health_events=health_events,
        )

    def _assess_ppe(
        self,
        camera_id: str,
        person: PersonObservation,
        item: str,
        prediction: PPEPrediction,
        timestamp: datetime,
    ) -> ComplianceEventDraft | None:
        region_name = self.item_regions.get(item, item)
        region = next((r for r in person.regions if r.name == region_name), None)
        observation = PPEObservation(
            item=item,
            state=prediction.state,
            confidence=prediction.confidence,
            region_visible=region is not None
            and region.visibility in ("visible", "partly_visible"),
            min_pixel_ok=region is not None
            and region.area_pixels >= self.min_pixels.get(item, 0.0),
            timestamp=timestamp,
        )
        return self.state_machine.observe(
            camera_id=camera_id,
            track_id=person.track_id,
            observation=observation,
            model_version=self.person_model.version,
            config_version=self.config_version,
        )
