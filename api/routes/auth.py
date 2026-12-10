from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.auth.security import (
    Identity,
    login_rate_limiter,
    require_admin,
    require_identity,
)
from api.auth.tokens import create_access_token
from api.config import settings
from api.db.models import ServiceToken, User
from api.db.session import get_db
from api.schemas import (
    ServiceTokenCreatedOut,
    ServiceTokenIn,
    ServiceTokenOut,
    UserIn,
    UserOut,
)
from api.services import store

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    username: str
    password: str


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.post("/login")
def login(
    payload: LoginIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    client_key = request.client.host if request.client else "unknown"
    if not login_rate_limiter.check(f"{client_key}:{payload.username}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts; try again later",
        )
    user = store.authenticate_user(db, payload.username, payload.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    token = create_access_token(
        subject=user.username,
        role=user.role,
        ttl_seconds=settings.TOKEN_TTL_SECONDS,
        secret=settings.JWT_SECRET,
    )
    store.log_audit(
        db,
        actor=user.username,
        action="login",
        target=user.username,
        request_id=_request_id(request),
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": settings.TOKEN_TTL_SECONDS,
        "subject": user.username,
        "username": user.username,
        "role": user.role,
    }


@router.get("/me")
def me(identity: Identity = Depends(require_identity)) -> dict[str, str]:
    return {"name": identity.name, "role": identity.role, "kind": identity.kind}


@router.get("/users", response_model=list[UserOut])
def list_users(
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> list[User]:
    del admin
    return store.list_users(db)


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> User:
    try:
        return store.create_user(db, payload, actor=admin.name, request_id=_request_id(request))
    except FileExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/service-tokens", response_model=list[ServiceTokenOut])
def list_service_tokens(
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> list[ServiceToken]:
    del admin
    return store.list_service_tokens(db)


@router.post(
    "/service-tokens",
    response_model=ServiceTokenCreatedOut,
    status_code=status.HTTP_201_CREATED,
)
def create_service_token(
    payload: ServiceTokenIn,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> ServiceTokenCreatedOut:
    row, raw_token = store.create_service_token(
        db, payload, actor=admin.name, request_id=_request_id(request)
    )
    return ServiceTokenCreatedOut(
        id=row.id,
        name=row.name,
        scope=row.scope,
        active=row.active,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        token=raw_token,
    )


@router.delete("/service-tokens/{token_id}", response_model=ServiceTokenOut)
def revoke_service_token(
    token_id: str,
    request: Request,
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> ServiceToken:
    row = store.revoke_service_token(
        db, token_id, actor=admin.name, request_id=_request_id(request)
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Service token not found"
        )
    return row
