from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.auth.security import Identity, require_identity
from api.db.models import Site
from api.db.session import get_db
from api.schemas import SiteOut
from api.services import store

router = APIRouter(prefix="/sites", tags=["sites"])


@router.get("", response_model=list[SiteOut])
def list_sites(
    db: Session = Depends(get_db),
    identity: Identity = Depends(require_identity),
) -> list[Site]:
    del identity
    return store.list_sites(db)
