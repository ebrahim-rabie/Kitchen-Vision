from datetime import datetime, timezone

from api.db.session import SessionLocal
from api.services.evidence import purge_expired_evidence


def run_evidence_retention(now: datetime | None = None) -> int:
    with SessionLocal() as session:
        return purge_expired_evidence(session, now=now or datetime.now(timezone.utc))


if __name__ == "__main__":
    purged = run_evidence_retention()
    print(f"Purged {purged} expired evidence objects")
