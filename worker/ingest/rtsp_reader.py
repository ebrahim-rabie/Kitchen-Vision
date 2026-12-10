import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, Protocol

from worker.health import HealthMonitor
from worker.ingest.reconnect import ReconnectPolicy, redact_rtsp_url
from worker.metrics import WorkerMetrics
from worker.pipeline.frame_types import Frame
from worker.pipeline.scheduler import BoundedLatestQueue


class FrameCapture(Protocol):
    def isOpened(self) -> bool: ...

    def read(self) -> tuple[bool, Any]: ...

    def release(self) -> None: ...


def _default_open_rtsp(url: str) -> FrameCapture:
    import cv2

    return cv2.VideoCapture(url, cv2.CAP_FFMPEG)


class RTSPCameraReader:
    """Isolated per-camera RTSP reader with exponential reconnect & credential redaction."""

    def __init__(
        self,
        camera_id: str,
        rtsp_url: str,
        queue: BoundedLatestQueue,
        health_monitor: HealthMonitor,
        metrics: WorkerMetrics | None = None,
        reconnect_policy: ReconnectPolicy | None = None,
        capture_factory: Callable[[str], FrameCapture] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.camera_id = camera_id
        self._rtsp_url = rtsp_url
        self.redacted_url = redact_rtsp_url(rtsp_url)
        self.queue = queue
        self.health_monitor = health_monitor
        self.metrics = metrics or WorkerMetrics()
        self.reconnect_policy = reconnect_policy or ReconnectPolicy()
        self._capture_factory = capture_factory or _default_open_rtsp
        self._sleep = sleep_fn or time.sleep
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_error: str | None = None

    def run_loop(self, max_frames: int | None = None) -> int:
        decoded = 0
        while not self._stop.is_set():
            capture: FrameCapture | None = None
            try:
                capture = self._capture_factory(self._rtsp_url)
                if not capture.isOpened():
                    raise RuntimeError(f"Failed to open RTSP stream: {self.redacted_url}")
                self.reconnect_policy.reset()
                while not self._stop.is_set():
                    ok, image = capture.read()
                    if not ok:
                        raise RuntimeError(f"RTSP read failed: {self.redacted_url}")
                    now = datetime.now(timezone.utc)
                    dropped = self.queue.put(
                        Frame(camera_id=self.camera_id, timestamp=now, image=image)
                    )
                    self.metrics.record_decoded(self.camera_id)
                    if dropped:
                        self.metrics.record_dropped(self.camera_id, dropped)
                    self.health_monitor.update(self.camera_id, now, stale=dropped > 0)
                    decoded += 1
                    if max_frames is not None and decoded >= max_frames:
                        return decoded
            except Exception as exc:
                self.last_error = redact_rtsp_url(str(exc))
                self.health_monitor.record_reconnect(self.camera_id)
                self.metrics.record_reconnect(self.camera_id)
                delay = self.reconnect_policy.next_delay()
                if delay is None:
                    break
                self._sleep(delay)
            finally:
                if capture is not None:
                    capture.release()
        return decoded

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self.run_loop, name=f"rtsp-{self.camera_id}", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
