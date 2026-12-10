from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from api.auth.security import Identity, require_admin, require_identity
from api.db.models import Camera, CameraConfig, CameraHealthEvent
from api.db.session import get_db
from api.schemas import (
    CameraConfigIn,
    CameraConfigOut,
    CameraIn,
    CameraOut,
    CameraPatch,
    HealthOut,
    Page,
)
from api.services import store

router = APIRouter(prefix="/cameras", tags=["cameras"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("", response_model=Page[CameraOut])
def list_cameras(
    site_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_identity),
) -> Page[Camera]:
    del identity
    rows = store.list_cameras(db, site_id, status_filter)
    return Page(items=rows, total=len(rows), page=1, page_size=len(rows) or 1)


@router.post("", response_model=CameraOut, status_code=status.HTTP_201_CREATED)
def create_camera(
    payload: CameraIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> Camera:
    try:
        return store.create_camera(db, payload, actor=admin.name, request_id=_request_id(request))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.patch("/{camera_id}", response_model=CameraOut)
def update_camera(
    camera_id: str,
    payload: CameraPatch,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> Camera:
    camera = store.update_camera(
        db, camera_id, payload, actor=admin.name, request_id=_request_id(request)
    )
    if camera is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    return camera


@router.get("/{camera_id}/configs", response_model=list[CameraConfigOut])
def list_camera_configs(
    camera_id: str,
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_identity),
) -> list[CameraConfig]:
    del identity
    rows = store.list_camera_configs(db, camera_id)
    if rows is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    return rows


@router.post(
    "/{camera_id}/configs",
    response_model=CameraConfigOut,
    status_code=status.HTTP_201_CREATED,
)
def create_camera_config(
    camera_id: str,
    payload: CameraConfigIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> CameraConfig:
    config = store.create_camera_config(
        db, camera_id, payload, actor=admin.name, request_id=_request_id(request)
    )
    if config is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    return config


@router.get("/{camera_id}/health", response_model=list[HealthOut])
def camera_health(
    camera_id: str,
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_identity),
) -> list[CameraHealthEvent]:
    del identity
    return store.list_camera_health(db, camera_id)
