from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np

from training.video_regression import GroundTruthViolation, evaluate_clip_events
from worker.health import HealthMonitor
from worker.ingest.reconnect import ReconnectPolicy, redact_rtsp_url
from worker.ingest.rtsp_reader import RTSPCameraReader
from worker.logic.count_events import CountEventDraft
from worker.logic.ppe_state_machine import ComplianceEventDraft
from worker.metrics import WorkerMetrics
from worker.models.adapters import (
    TrackedPersonPPEAdapter,
    TrackedUtensilAdapter,
    associate_region_to_person,
)
from worker.pipeline.frame_types import BBox, Frame, PPEPrediction
from worker.pipeline.scheduler import BoundedLatestQueue, InferenceScheduler
from worker.tracking.iou_tracker import DetectionInput, IoUTracker, TrackedDetection


class _StubDetector:
    version = "stub-det-v1"

    def __init__(self, detections: list[DetectionInput]) -> None:
        self._detections = detections

    def detect(self, frame: Frame) -> list[DetectionInput]:
        del frame
        return self._detections


class _StubClassifier:
    def predict_region(self, image: object, bbox: BBox, item: str) -> PPEPrediction:
        del image, item
        return PPEPrediction(state="present", confidence=0.95, evidence_bbox=bbox)


def test_iou_tracker_two_stage_and_camera_isolation() -> None:
    tracker = IoUTracker(prefix="p", high_thresh=0.5, low_thresh=0.2, iou_thresh=0.3, max_age=2)
    f1 = tracker.update("cam-1", [DetectionInput("person", (10, 10, 110, 210), 0.9)])
    assert len(f1) == 1
    tid = f1[0].track_id
    assert tid.startswith("p-cam-1-")

    # Low-confidence detection still matches existing track in stage 2
    f2 = tracker.update("cam-1", [DetectionInput("person", (12, 10, 112, 210), 0.35)])
    assert f2[0].track_id == tid
    assert f2[0].hits == 2

    # Different camera gets isolated track namespace
    other = tracker.update("cam-2", [DetectionInput("person", (10, 10, 110, 210), 0.9)])
    assert other[0].track_id != tid
    assert other[0].track_id.startswith("p-cam-2-")


def test_region_association_and_adapters() -> None:
    p1 = TrackedDetection("p1", "person", (0, 0, 100, 200), 0.9, 1)
    p2 = TrackedDetection("p2", "person", (50, 0, 150, 200), 0.9, 1)
    # Unambiguously inside p1
    assert associate_region_to_person((10, 10, 40, 40), [p1, p2]) == "p1"
    # Ambiguously inside both p1 and p2 -> abstains (None)
    assert associate_region_to_person((60, 10, 90, 40), [p1, p2]) is None

    img = np.zeros((300, 300, 3), dtype=np.uint8)
    frame = Frame("cam-1", datetime(2026, 1, 1, tzinfo=timezone.utc), image=img)
    det = _StubDetector(
        [
            DetectionInput("person", (10, 10, 210, 260), 0.95),
            DetectionInput("head", (60, 20, 120, 80), 0.9),  # 3600 px^2 -> visible
            DetectionInput("hands", (20, 150, 30, 160), 0.9),  # 100 px^2 -> too_small
        ]
    )
    adapter = TrackedPersonPPEAdapter(det, _StubClassifier())
    people = adapter.predict(frame)
    assert len(people) == 1
    assert people[0].ppe["hair_cover"].state == "present"
    assert people[0].ppe["gloves"].state == "not_assessable"

    utensil_adapter = TrackedUtensilAdapter(
        _StubDetector([DetectionInput("cup", (10, 10, 40, 40), 0.88)])
    )
    utensils = utensil_adapter.predict(frame)
    assert len(utensils) == 1 and utensils[0].class_name == "cup"


def test_video_regression_evaluator() -> None:
    start = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    emitted_comp = [
        ComplianceEventDraft(
            camera_id="cam-1",
            track_id="p1",
            item="gloves",
            status="violation",
            occurred_at=start + timedelta(seconds=10),
            confidence=0.92,
            model_version="m1",
            config_version="c1",
            idempotency_key="k1",
        )
    ]
    emitted_cnt = [
        CountEventDraft(
            camera_id="cam-1",
            track_id=f"cup-{i}",
            class_name="cup",
            mode="line_crossing",
            direction="positive",
            occurred_at=start + timedelta(seconds=i),
            confidence=0.9,
            model_version="m2",
            config_version="c1",
            idempotency_key=f"ck-{i}",
        )
        for i in range(10)
    ]
    report = evaluate_clip_events(
        clip_start=start,
        duration_seconds=300.0,
        emitted_compliance=emitted_comp,
        emitted_counts=emitted_cnt,
        gt_violations=[GroundTruthViolation("gloves", 9.0, 15.0)],
        gt_counts={"cup": 10},
    )
    assert report.passed is True
    assert report.ppe_precision == 1.0
    assert report.ppe_recall == 1.0
    assert report.count_mae == 0.0
    assert report.count_ape_by_class["cup"] == 0.0


def test_rtsp_redaction_reconnect_and_fault_isolation() -> None:
    url = "rtsp://kitchen_user:supersecret@192.168.1.50:554/stream1"
    redacted = redact_rtsp_url(url)
    assert "supersecret" not in redacted
    assert "kitchen_user" not in redacted
    assert "192.168.1.50:554/stream1" in redacted

    policy = ReconnectPolicy(base_delay=1.0, max_delay=4.0, factor=2.0, max_attempts=3)
    assert policy.next_delay() == 1.0
    assert policy.next_delay() == 2.0
    assert policy.next_delay() == 4.0
    assert policy.next_delay() is None
    policy.reset()
    assert policy.next_delay() == 1.0

    # Simulate flaky RTSP stream: first open fails, second yields 2 frames
    opens = {"count": 0}

    class _FlakyCapture:
        def __init__(self, fail: bool) -> None:
            self._fail = fail
            self._reads = 0

        def isOpened(self) -> bool:
            return not self._fail

        def read(self) -> tuple[bool, Any]:
            self._reads += 1
            if self._reads <= 2:
                return True, np.zeros((16, 16, 3), dtype=np.uint8)
            return False, None

        def release(self) -> None:
            pass

    def factory(_url: str) -> _FlakyCapture:
        opens["count"] += 1
        return _FlakyCapture(fail=(opens["count"] == 1))

    q = BoundedLatestQueue(maxsize=1)
    hm = HealthMonitor()
    metrics = WorkerMetrics()
    reader = RTSPCameraReader(
        camera_id="cam-1",
        rtsp_url=url,
        queue=q,
        health_monitor=hm,
        metrics=metrics,
        reconnect_policy=ReconnectPolicy(base_delay=0.01, max_attempts=3),
        capture_factory=factory,
        sleep_fn=lambda _: None,
    )
    decoded = reader.run_loop(max_frames=2)
    assert decoded == 2
    assert q.dropped_count == 1  # maxsize=1 drops older stale frame
    assert reader.last_error is not None and "supersecret" not in reader.last_error

    # Fault isolation across cameras in InferenceScheduler
    q_good = BoundedLatestQueue(maxsize=1)
    q_bad = BoundedLatestQueue(maxsize=1)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    q_good.put(Frame("cam-good", now))
    q_bad.put(Frame("cam-bad", now))
    handled: list[str] = []

    def _boom(_frame: Frame) -> None:
        raise RuntimeError("oom")

    scheduler = InferenceScheduler(hm, metrics)
    scheduler.register_camera("cam-bad", q_bad, _boom)
    scheduler.register_camera("cam-good", q_good, lambda f: handled.append(f.camera_id))

    assert scheduler.step(now_monotonic=10.0) == 1
    assert handled == ["cam-good"]
    assert hm.get("cam-bad").state == "degraded"
    assert hm.get("cam-good").state == "online"
    assert "kv_worker_frames_decoded_total" in metrics.to_prometheus()


def test_scheduler_next_run_at() -> None:
    from api.jobs.scheduler import next_run_at

    base = datetime(2026, 1, 5, 7, 30, tzinfo=timezone.utc)  # Monday
    assert next_run_at("hourly", "UTC", after=base) == datetime(
        2026, 1, 5, 8, 0, tzinfo=timezone.utc
    )
    assert next_run_at("daily@08:00", "UTC", after=base) == datetime(
        2026, 1, 5, 8, 0, tzinfo=timezone.utc
    )
    assert next_run_at("weekly@tue@09:00", "UTC", after=base) == datetime(
        2026, 1, 6, 9, 0, tzinfo=timezone.utc
    )
