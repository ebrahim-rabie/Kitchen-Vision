import re
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from api.auth.security import Identity, require_identity, require_ingest, require_reviewer
from api.auth.tokens import sign_evidence_token, verify_evidence_token
from api.config import settings
from api.db.models import ComplianceEvent, EvidenceObject
from api.db.session import get_db
from api.schemas import EventOut, EvidenceOut, Page, ReviewIn
from api.services import evidence as evidence_service
from api.services import store

router = APIRouter(prefix="/events", tags=["events"])
evidence_router = APIRouter(tags=["evidence"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


@router.get("", response_model=Page[EventOut])
def list_events(
    site_id: int | None = Query(default=None),
    camera_id: str | None = Query(default=None),
    item: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    start: datetime | None = Query(default=None, alias="from"),
    end: datetime | None = Query(default=None, alias="to"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_identity),
) -> Page[ComplianceEvent]:
    del identity
    rows, total = store.list_events(
        db, site_id, camera_id, item, status_filter, start, end, page, page_size
    )
    return Page(items=rows, total=total, page=page, page_size=page_size)


@router.get("/{event_id}", response_model=EventOut)
def get_event(
    event_id: str,
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_identity),
) -> ComplianceEvent:
    del identity
    event = store.get_event(db, event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    return event


@router.post("/{event_id}/review", response_model=EventOut)
def review_event(
    event_id: str,
    payload: ReviewIn,
    request: Request,
    db: Session = Depends(get_db),
    reviewer: Identity = Depends(require_reviewer),
) -> ComplianceEvent:
    event = store.review_event(
        db,
        event_id,
        reviewer.name,
        payload.disposition,
        payload.reason,
        request_id=_request_id(request),
    )
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    return event


@evidence_router.post(
    "/evidence", response_model=EvidenceOut, status_code=status.HTTP_201_CREATED
)
async def upload_evidence(
    camera_id: str = Form(...),
    event_id: str | None = Form(default=None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_ingest),
) -> EvidenceObject:
    del identity
    data = await file.read()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Empty evidence file"
        )
    content_type = file.content_type or "image/jpeg"
    try:
        return evidence_service.save_evidence(
            db,
            camera_id=camera_id,
            data=data,
            content_type=content_type,
            event_id=event_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@evidence_router.get("/evidence/{opaque_key}")
def evidence_metadata(
    opaque_key: str,
    request: Request,
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_identity),
) -> dict[str, object]:
    obj = store.get_evidence_object(db, opaque_key)
    if obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence not found")
    if _as_utc(obj.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Evidence expired")
    ttl = min(settings.EVIDENCE_URL_TTL_SECONDS, 300)
    signed = sign_evidence_token(opaque_key, identity.name, ttl, settings.JWT_SECRET)
    store.log_audit(
        db,
        actor=identity.name,
        action="request_evidence",
        target=opaque_key,
        request_id=_request_id(request),
    )
    return {
        "opaque_key": opaque_key,
        "expires_in": ttl,
        "content_type": obj.content_type,
        "byte_size": obj.byte_size,
        "sha256": obj.sha256,
        "content_url": f"/api/v1/evidence/content/{opaque_key}?token={signed}",
    }


@evidence_router.get("/evidence/content/{opaque_key}")
def evidence_content(
    opaque_key: str,
    request: Request,
    token: str = Query(...),
    download: bool = Query(default=False),
    filename: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    try:
        actor = verify_evidence_token(token, opaque_key, settings.JWT_SECRET)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    obj = store.get_evidence_object(db, opaque_key)
    if obj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence not found")
    if _as_utc(obj.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Evidence expired")
    try:
        raw_bytes = evidence_service.read_evidence_bytes(obj)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Evidence blob missing"
        ) from exc

    store.log_audit(
        db,
        actor=actor,
        action="download_evidence" if download else "view_evidence",
        target=opaque_key,
        request_id=_request_id(request),
    )
    headers = {"Cache-Control": "private, no-store"}
    if download:
        default_ext = ".mp4" if obj.content_type == "video/mp4" else ".jpg"
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename or "").strip("._")
        if not safe_name:
            safe_name = f"evidence_{opaque_key[:12]}{default_ext}"
        headers["Content-Disposition"] = f'attachment; filename="{safe_name}"'
    return Response(
        content=raw_bytes,
        media_type=obj.content_type,
        headers=headers,
    )
