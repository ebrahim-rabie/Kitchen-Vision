import hashlib
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from worker.pipeline.frame_types import Frame


@dataclass(frozen=True)
class CapturedEvidenceFrame:
    role: str  # "pre" | "on" | "post"
    timestamp: datetime
    jpeg_bytes: bytes
    sha256: str


def encode_evidence_jpeg(
    image: Any,
    max_long_edge: int = 1280,
    quality: int = 85,
) -> bytes:
    import cv2

    height, width = image.shape[:2]
    long_edge = max(height, width)
    resized = image
    if long_edge > max_long_edge:
        scale = max_long_edge / float(long_edge)
        resized = cv2.resize(
            image,
            (max(1, int(width * scale)), max(1, int(height * scale))),
            interpolation=cv2.INTER_AREA,
        )
    ok, encoded = cv2.imencode(".jpg", resized, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("Failed to encode evidence frame as JPEG")
    return bytes(encoded.tobytes())


class FrameRingBuffer:
    def __init__(self, maxlen: int = 15) -> None:
        self._frames: deque[Frame] = deque(maxlen=maxlen)

    def push(self, frame: Frame) -> None:
        if frame.image is not None:
            self._frames.append(frame)

    def capture_episode(
        self,
        event_timestamp: datetime,
        post_frame: Frame | None = None,
        max_long_edge: int = 1280,
    ) -> list[CapturedEvidenceFrame]:
        selected: list[tuple[str, Frame]] = []
        before = [f for f in self._frames if f.timestamp < event_timestamp]
        on_or_after = [f for f in self._frames if f.timestamp >= event_timestamp]

        if before:
            selected.append(("pre", before[-1]))
        if on_or_after:
            selected.append(("on", on_or_after[0]))
        if post_frame is not None and post_frame.image is not None:
            selected.append(("post", post_frame))
        elif len(on_or_after) > 1:
            selected.append(("post", on_or_after[-1]))

        captured: list[CapturedEvidenceFrame] = []
        for role, frame in selected[:3]:
            jpeg = encode_evidence_jpeg(frame.image, max_long_edge=max_long_edge)
            captured.append(
                CapturedEvidenceFrame(
                    role=role,
                    timestamp=frame.timestamp,
                    jpeg_bytes=jpeg,
                    sha256=hashlib.sha256(jpeg).hexdigest(),
                )
            )
        return captured
