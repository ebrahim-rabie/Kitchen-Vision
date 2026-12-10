from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from api.auth.security import Identity, require_ingest
from api.db.session import get_db
from api.schemas import CameraHealthIn, ComplianceEventIn, CountEventIn, IngestResult
from api.services import store

router = APIRouter(prefix="/ingest", tags=["ingest"])


@router.post("/compliance-events", response_model=IngestResult)
def ingest_compliance_events(
    events: list[ComplianceEventIn],
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_ingest),
) -> IngestResult:
    del identity
    accepted = 0
    duplicates = 0
    for payload in events:
        try:
            _, inserted = store.ingest_compliance_event(db, payload)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc
        if inserted:
            accepted += 1
        else:
            duplicates += 1
    return IngestResult(accepted=accepted, duplicates=duplicates)


@router.post("/count-events", response_model=IngestResult)
def ingest_count_events(
    events: list[CountEventIn],
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_ingest),
) -> IngestResult:
    del identity
    accepted = 0
    duplicates = 0
    for payload in events:
        try:
            _, inserted = store.ingest_count_event(db, payload)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc
        if inserted:
            accepted += 1
        else:
            duplicates += 1
    return IngestResult(accepted=accepted, duplicates=duplicates)


@router.post("/camera-health", response_model=IngestResult)
def ingest_camera_health(
    events: list[CameraHealthIn],
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_ingest),
) -> IngestResult:
    del identity
    accepted = 0
    for payload in events:
        try:
            store.ingest_camera_health(db, payload)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc
        accepted += 1
    return IngestResult(accepted=accepted, duplicates=0)
