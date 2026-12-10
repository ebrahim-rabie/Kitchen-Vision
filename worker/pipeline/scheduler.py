import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from worker.health import HealthMonitor
from worker.metrics import WorkerMetrics
from worker.pipeline.frame_types import Frame


class BoundedLatestQueue:
    """Thread-safe bounded queue that drops oldest stale frames when full."""

    def __init__(self, maxsize: int = 1) -> None:
        if maxsize < 1:
            raise ValueError("maxsize must be >= 1")
        self.maxsize = maxsize
        self._buf: deque[Frame] = deque()
        self._lock = threading.Lock()
        self.dropped_count = 0

    def put(self, frame: Frame) -> int:
        dropped = 0
        with self._lock:
            while len(self._buf) >= self.maxsize:
                self._buf.popleft()
                self.dropped_count += 1
                dropped += 1
            self._buf.append(frame)
        return dropped

    def get_nowait(self) -> Frame | None:
        with self._lock:
            if not self._buf:
                return None
            return self._buf.popleft()

    def size(self) -> int:
        with self._lock:
            return len(self._buf)


class TaskRateLimiter:
    """Allows task execution at most `fps` times per second based on timestamps."""

    def __init__(self, fps: float) -> None:
        self.min_interval = 1.0 / fps if fps > 0 else 0.0
        self._last_ts: float | None = None

    def allow(self, now_monotonic: float) -> bool:
        if self._last_ts is None or (now_monotonic - self._last_ts) >= self.min_interval:
            self._last_ts = now_monotonic
            return True
        return False


@dataclass
class _CameraSlot:
    camera_id: str
    queue: BoundedLatestQueue
    limiter: TaskRateLimiter
    handler: Callable[[Frame], None]


class InferenceScheduler:
    """Schedules bounded latest-frame processing across cameras with fault isolation."""

    def __init__(
        self,
        health_monitor: HealthMonitor,
        metrics: WorkerMetrics | None = None,
    ) -> None:
        self.health_monitor = health_monitor
        self.metrics = metrics or WorkerMetrics()
        self._slots: dict[str, _CameraSlot] = {}

    def register_camera(
        self,
        camera_id: str,
        queue: BoundedLatestQueue,
        handler: Callable[[Frame], None],
        target_fps: float = 5.0,
    ) -> None:
        self.health_monitor.register(camera_id)
        self._slots[camera_id] = _CameraSlot(
            camera_id=camera_id,
            queue=queue,
            limiter=TaskRateLimiter(target_fps),
            handler=handler,
        )

    def step(self, now_monotonic: float | None = None) -> int:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        processed = 0
        for slot in list(self._slots.values()):
            frame = slot.queue.get_nowait()
            if frame is None:
                continue
            if not slot.limiter.allow(now):
                self.metrics.record_dropped(slot.camera_id)
                continue
            started = time.perf_counter()
            try:
                slot.handler(frame)
            except Exception:
                self.metrics.record_error(slot.camera_id)
                self.health_monitor.update(slot.camera_id, frame.timestamp, stale=True)
                continue
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            self.metrics.record_inference(slot.camera_id, elapsed_ms)
            self.health_monitor.update(slot.camera_id, frame.timestamp, stale=False)
            processed += 1
        return processed
