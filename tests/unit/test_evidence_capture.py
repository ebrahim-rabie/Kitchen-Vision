from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from api.auth.tokens import (
    create_access_token,
    decode_access_token,
    sign_evidence_token,
    verify_evidence_token,
)
from worker.pipeline.frame_types import Frame
from worker.publisher.evidence import FrameRingBuffer, encode_evidence_jpeg


def test_encode_evidence_jpeg_resizes_long_edge() -> None:
    import cv2

    image = np.full((1080, 1920, 3), 120, dtype=np.uint8)
    jpeg = encode_evidence_jpeg(image, max_long_edge=1280)
    decoded = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded is not None
    assert max(decoded.shape[:2]) == 1280


def test_frame_ring_buffer_captures_pre_on_post() -> None:
    start = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    img = np.zeros((100, 120, 3), dtype=np.uint8)
    buf = FrameRingBuffer(maxlen=10)
    buf.push(Frame("cam-pilot-01", start, image=img))
    buf.push(Frame("cam-pilot-01", start + timedelta(seconds=1), image=img))
    buf.push(Frame("cam-pilot-01", start + timedelta(seconds=2), image=img))

    captured = buf.capture_episode(start + timedelta(seconds=1))
    assert [item.role for item in captured] == ["pre", "on", "post"]
    assert all(len(item.sha256) == 64 and len(item.jpeg_bytes) > 0 for item in captured)


def test_jwt_and_evidence_tokens_reject_tampering() -> None:
    token = create_access_token("alice", "reviewer", ttl_seconds=60, secret="s1")
    claims = decode_access_token(token, "s1")
    assert claims["sub"] == "alice"
    assert claims["role"] == "reviewer"

    with pytest.raises(ValueError):
        decode_access_token(token, "wrong-secret")

    ev_tok = sign_evidence_token("abcdef123456", "alice", ttl_seconds=60, secret="s1")
    assert verify_evidence_token(ev_tok, "abcdef123456", "s1") == "alice"
    with pytest.raises(ValueError):
        verify_evidence_token(ev_tok, "otherkey9999", "s1")
