import base64
import hashlib
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.config import settings
from api.db.models import AuditLog, Camera, ComplianceEvent, EvidenceObject, Site

_SAFE_KEY = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


def _derive_fernet_key(secret: str) -> bytes:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


class EvidenceStore(Protocol):
    def put(self, opaque_key: str, data: bytes) -> str: ...

    def get(self, storage_path: str) -> bytes: ...

    def delete(self, storage_path: str) -> None: ...


class LocalEncryptedEvidenceStore:
    def __init__(self, root_dir: Path, secret: str) -> None:
        self.root_dir = root_dir
        self._fernet = Fernet(_derive_fernet_key(secret))

    def put(self, opaque_key: str, data: bytes) -> str:
        if not _SAFE_KEY.match(opaque_key):
            raise ValueError(f"Unsafe evidence key: {opaque_key}")
        self.root_dir.mkdir(parents=True, exist_ok=True)
        path = self.root_dir / f"{opaque_key}.bin"
        encrypted = self._fernet.encrypt(data)
        path.write_bytes(encrypted)
        return str(path)

    def get(self, storage_path: str) -> bytes:
        path = Path(storage_path)
        if not path.is_file():
            raise FileNotFoundError(f"Evidence blob missing: {storage_path}")
        return self._fernet.decrypt(path.read_bytes())

    def delete(self, storage_path: str) -> None:
        path = Path(storage_path)
        if path.is_file():
            path.unlink()


def default_evidence_store() -> LocalEncryptedEvidenceStore:
    return LocalEncryptedEvidenceStore(Path(settings.EVIDENCE_DIR), settings.JWT_SECRET)


def save_evidence(
    db: Session,
    camera_id: str,
    data: bytes,
    content_type: str = "image/jpeg",
    event_id: str | None = None,
    store_backend: EvidenceStore | None = None,
    now: datetime | None = None,
) -> EvidenceObject:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise ValueError(f"Unknown camera: {camera_id}")
    site = db.get(Site, camera.site_id)
    retention_days = site.retention_days if site is not None else 30

    event: ComplianceEvent | None = None
    if event_id is not None:
        event = db.get(ComplianceEvent, event_id)
        if event is None:
            raise ValueError(f"Unknown event: {event_id}")

    backend = store_backend or default_evidence_store()
    opaque_key = uuid4().hex
    checksum = hashlib.sha256(data).hexdigest()
    storage_path = backend.put(opaque_key, data)
    created_at = now or datetime.now(timezone.utc)
    expires_at = created_at + timedelta(days=retention_days)

    row = EvidenceObject(
        opaque_key=opaque_key,
        event_id=event_id,
        camera_id=camera_id,
        content_type=content_type,
        byte_size=len(data),
        sha256=checksum,
        storage_path=storage_path,
        created_at=created_at,
        expires_at=expires_at,
    )
    db.add(row)
    if event is not None:
        event.evidence_key = opaque_key
    db.commit()
    db.refresh(row)
    return row


def read_evidence_bytes(
    row: EvidenceObject,
    store_backend: EvidenceStore | None = None,
) -> bytes:
    backend = store_backend or default_evidence_store()
    data = backend.get(row.storage_path)
    actual_sha = hashlib.sha256(data).hexdigest()
    if actual_sha != row.sha256:
        raise RuntimeError(f"Evidence checksum mismatch for {row.opaque_key}")
    return data


def purge_expired_evidence(
    db: Session,
    now: datetime | None = None,
    store_backend: EvidenceStore | None = None,
) -> int:
    cutoff = now or datetime.now(timezone.utc)
    backend = store_backend or default_evidence_store()
    expired = list(
        db.scalars(select(EvidenceObject).where(EvidenceObject.expires_at <= cutoff))
    )
    if not expired:
        return 0
    for obj in expired:
        backend.delete(obj.storage_path)
        if obj.event_id:
            event = db.get(ComplianceEvent, obj.event_id)
            if event is not None and event.evidence_key == obj.opaque_key:
                event.evidence_key = None
        db.delete(obj)
    db.add(
        AuditLog(
            actor="svc:retention",
            action="purge_expired_evidence",
            target=f"count={len(expired)}",
            occurred_at=cutoff,
        )
    )
    db.commit()
    return len(expired)
