import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from api.auth.security import Identity, require_admin, require_identity
from api.db.models import ReportSchedule
from api.db.session import get_db
from api.schemas import ScheduleIn, ScheduleOut, SchedulePatch
from api.services import store

router = APIRouter(prefix="/report-schedules", tags=["reports"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("", response_model=list[ScheduleOut])
def list_schedules(
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_identity),
) -> list[ReportSchedule]:
    del identity
    return store.list_schedules(db)


@router.post("", response_model=ScheduleOut, status_code=status.HTTP_201_CREATED)
def create_schedule(
    payload: ScheduleIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> ReportSchedule:
    try:
        return store.create_schedule(db, payload, actor=admin.name, request_id=_request_id(request))
    except FileExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.patch("/{schedule_id}", response_model=ScheduleOut)
def patch_schedule(
    schedule_id: str,
    payload: SchedulePatch,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> ReportSchedule:
    schedule = store.patch_schedule(
        db, schedule_id, payload, actor=admin.name, request_id=_request_id(request)
    )
    if schedule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    return schedule


def filters_of(schedule: ScheduleOut) -> dict[str, object]:
    return json.loads(schedule.filters_json)
