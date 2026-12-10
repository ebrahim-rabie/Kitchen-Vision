import threading
from collections import deque
from dataclasses import dataclass, field


@dataclass
class _CameraMetrics:
    frames_decoded: int = 0
    frames_inferred: int = 0
    stale_frames_dropped: int = 0
    reconnect_attempts: int = 0
    inference_errors: int = 0
    latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=200))

    def p95_latency_ms(self) -> float:
        if not self.latencies_ms:
            return 0.0
        ordered = sorted(self.latencies_ms)
        idx = min(len(ordered) - 1, int(0.95 * (len(ordered) - 1)))
        return round(ordered[idx], 3)


class WorkerMetrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cameras: dict[str, _CameraMetrics] = {}

    def _entry(self, camera_id: str) -> _CameraMetrics:
        return self._cameras.setdefault(camera_id, _CameraMetrics())

    def record_decoded(self, camera_id: str) -> None:
        with self._lock:
            self._entry(camera_id).frames_decoded += 1

    def record_dropped(self, camera_id: str, count: int = 1) -> None:
        with self._lock:
            self._entry(camera_id).stale_frames_dropped += count

    def record_reconnect(self, camera_id: str) -> None:
        with self._lock:
            self._entry(camera_id).reconnect_attempts += 1

    def record_inference(self, camera_id: str, latency_ms: float) -> None:
        with self._lock:
            entry = self._entry(camera_id)
            entry.frames_inferred += 1
            entry.latencies_ms.append(latency_ms)

    def record_error(self, camera_id: str) -> None:
        with self._lock:
            self._entry(camera_id).inference_errors += 1

    def snapshot(self) -> dict[str, dict[str, float | int]]:
        with self._lock:
            return {
                cam_id: {
                    "frames_decoded": m.frames_decoded,
                    "frames_inferred": m.frames_inferred,
                    "stale_frames_dropped": m.stale_frames_dropped,
                    "reconnect_attempts": m.reconnect_attempts,
                    "inference_errors": m.inference_errors,
                    "p95_latency_ms": m.p95_latency_ms(),
                }
                for cam_id, m in sorted(self._cameras.items())
            }

    def to_prometheus(self) -> str:
        lines: list[str] = [
            "# HELP kv_worker_frames_decoded_total Frames decoded per camera",
            "# TYPE kv_worker_frames_decoded_total counter",
            "# HELP kv_worker_stale_frames_dropped_total Stale frames dropped due to backpressure",
            "# TYPE kv_worker_stale_frames_dropped_total counter",
            "# HELP kv_worker_inference_p95_ms Inference p95 latency in milliseconds",
            "# TYPE kv_worker_inference_p95_ms gauge",
        ]
        for cam_id, data in self.snapshot().items():
            lines.append(
                f'kv_worker_frames_decoded_total{{camera_id="{cam_id}"}} {data["frames_decoded"]}'
            )
            lines.append(
                f'kv_worker_stale_frames_dropped_total{{camera_id="{cam_id}"}} '
                f'{data["stale_frames_dropped"]}'
            )
            lines.append(
                f'kv_worker_inference_p95_ms{{camera_id="{cam_id}"}} {data["p95_latency_ms"]}'
            )
        return "\n".join(lines) + "\n"
