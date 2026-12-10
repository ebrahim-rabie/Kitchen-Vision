from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api.auth.security import Identity, require_admin
from api.db.models import AuditLog
from api.db.session import get_db
from api.schemas import AuditLogOut
from api.services import store

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", response_model=list[AuditLogOut])
def list_audit_logs(
    actor: str | None = Query(default=None),
    action: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    admin: Identity = Depends(require_admin),
) -> list[AuditLog]:
    del admin
    return store.list_audit_logs(db, actor=actor, action=action, limit=limit)
