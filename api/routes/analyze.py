import json
from collections.abc import Iterator
from dataclasses import asdict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from api.auth.security import Identity, require_identity
from api.db.session import SessionLocal, get_db
from api.services.media_processor import process_uploaded_media, stream_uploaded_media

router = APIRouter(prefix="/analyze", tags=["analyze"])
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB


def _check_upload(
    identity: Identity,
    persist: bool,
    data: bytes,
) -> None:
    can_persist = identity.kind == "dev_api_key" or identity.role in (
        "reviewer",
        "admin",
        "ingest",
    )
    if persist and not can_persist:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reviewer or admin role required to persist analyzed events",
        )
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded file is empty",
        )
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded file exceeds 50 MB limit",
        )


@router.post("/media")
async def analyze_media(
    file: UploadFile = File(...),
    camera_id: str = Form(default="cam-pilot-01"),
    sample_fps: float = Form(default=2.0),
    max_frames: int = Form(default=45),
    persist: bool = Form(default=True),
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_identity),
) -> dict[str, object]:
    data = await file.read()
    _check_upload(identity, persist, data)
    filename = file.filename or "upload.jpg"
    clamped_fps = max(0.5, min(sample_fps, 10.0))
    clamped_frames = max(1, min(max_frames, 120))
    try:
        result = process_uploaded_media(
            db=db,
            data=data,
            filename=filename,
            camera_id=camera_id,
            actor=identity.name,
            sample_fps=clamped_fps,
            max_frames=clamped_frames,
            persist=persist,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return asdict(result)


@router.post("/stream")
async def analyze_media_stream(
    file: UploadFile = File(...),
    camera_id: str = Form(default="cam-pilot-01"),
    sample_fps: float = Form(default=4.0),
    max_frames: int = Form(default=90),
    persist: bool = Form(default=True),
    identity: Identity = Depends(require_identity),
) -> StreamingResponse:
    data = await file.read()
    _check_upload(identity, persist, data)
    filename = file.filename or "upload.mp4"
    clamped_fps = max(0.5, min(sample_fps, 15.0))
    clamped_frames = max(1, min(max_frames, 180))

    def _ndjson_generator() -> Iterator[bytes]:
        with SessionLocal() as session:
            try:
                for chunk in stream_uploaded_media(
                    db=session,
                    data=data,
                    filename=filename,
                    camera_id=camera_id,
                    actor=identity.name,
                    sample_fps=clamped_fps,
                    max_frames=clamped_frames,
                    persist=persist,
                ):
                    yield (json.dumps(chunk) + "\n").encode("utf-8")
            except ValueError as exc:
                yield (json.dumps({"type": "error", "detail": str(exc)}) + "\n").encode("utf-8")

    return StreamingResponse(
        _ndjson_generator(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
