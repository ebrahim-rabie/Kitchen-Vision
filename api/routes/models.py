from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from api.auth.security import Identity, require_admin, require_identity
from api.db.models import ModelRelease
from api.db.session import get_db
from api.schemas import ModelPromoteIn, ModelReleaseIn, ModelReleaseOut
from api.services import store

router = APIRouter(prefix="/models", tags=["models"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("", response_model=list[ModelReleaseOut])
def list_models(
    task: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_identity),
) -> list[ModelRelease]:
    del identity
    return store.list_model_releases(db, task=task, status_filter=status_filter)


@router.post("", response_model=ModelReleaseOut, status_code=status.HTTP_201_CREATED)
def register_model(
    payload: ModelReleaseIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> ModelRelease:
    try:
        return store.register_model_release(
            db, payload, actor=admin.name, request_id=_request_id(request)
        )
    except FileExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{model_id}/promote", response_model=ModelReleaseOut)
def promote_model(
    model_id: str,
    payload: ModelPromoteIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> ModelRelease:
    try:
        row = store.promote_model_release(
            db,
            model_id,
            payload.target_status,
            actor=admin.name,
            request_id=_request_id(request),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Model release not found"
        )
    return row


@router.post("/{model_id}/rollback", response_model=ModelReleaseOut)
def rollback_model(
    model_id: str,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> ModelRelease:
    row = store.rollback_model_release(
        db, model_id, actor=admin.name, request_id=_request_id(request)
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Model release not found"
        )
    return row
