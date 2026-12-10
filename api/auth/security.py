import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.auth.tokens import decode_access_token, hash_service_token
from api.config import settings
from api.db.models import ServiceToken
from api.db.session import get_db

IdentityKind = Literal["user", "service", "dev_api_key"]


@dataclass(frozen=True)
class Identity:
    name: str
    role: str
    kind: IdentityKind = "user"


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}

    def check(self, key: str) -> bool:
        now = time.monotonic()
        bucket = self._hits.setdefault(key, deque())
        cutoff = now - self.window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            return False
        bucket.append(now)
        return True

    def reset(self) -> None:
        self._hits.clear()


login_rate_limiter = SlidingWindowRateLimiter(settings.LOGIN_RATE_LIMIT_PER_MIN)


def _lookup_service_token(db: Session, raw_token: str) -> Identity | None:
    token_hash = hash_service_token(raw_token)
    svc = db.scalar(
        select(ServiceToken).where(
            ServiceToken.token_hash == token_hash,
            ServiceToken.active.is_(True),
        )
    )
    if svc is None:
        return None
    svc.last_used_at = datetime.now(timezone.utc)
    db.commit()
    return Identity(name=f"svc:{svc.name}", role=svc.scope, kind="service")


def require_identity(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_role: str = Header(default="viewer"),
    db: Session = Depends(get_db),
) -> Identity:
    bearer: str | None = None
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization[7:].strip()

    if bearer:
        try:
            claims = decode_access_token(bearer, settings.JWT_SECRET)
            return Identity(name=str(claims["sub"]), role=str(claims["role"]), kind="user")
        except ValueError:
            pass
        svc_identity = _lookup_service_token(db, bearer)
        if svc_identity is not None:
            return svc_identity

    candidate = x_api_key or bearer
    if candidate:
        svc_identity = _lookup_service_token(db, candidate)
        if svc_identity is not None:
            return svc_identity
        if settings.ALLOW_DEV_API_KEY and candidate == settings.API_KEY:
            return Identity(name="api-key", role=x_role, kind="dev_api_key")

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing API credential",
    )


def require_reviewer(identity: Identity = Depends(require_identity)) -> Identity:
    if identity.role not in ("reviewer", "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Reviewer role required")
    return identity


def require_admin(identity: Identity = Depends(require_identity)) -> Identity:
    if identity.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return identity


def require_ingest(identity: Identity = Depends(require_identity)) -> Identity:
    if identity.kind == "dev_api_key":
        return identity
    if identity.kind == "service" and identity.role in ("ingest", "admin"):
        return identity
    if identity.role == "admin":
        return identity
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Ingest service or admin role required",
    )
