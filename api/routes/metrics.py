from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.db.models import Camera, ComplianceEvent, CountBucket, EvidenceObject, ReportSchedule
from api.db.session import get_db

router = APIRouter(tags=["metrics"])


@router.get("/metrics")
def prometheus_metrics(db: Session = Depends(get_db)) -> Response:
    active_cams = db.scalar(
        select(func.count()).select_from(Camera).where(Camera.active.is_(True))
    ) or 0
    inactive_cams = db.scalar(
        select(func.count()).select_from(Camera).where(Camera.active.is_(False))
    ) or 0
    event_counts = {
        status: db.scalar(
            select(func.count())
            .select_from(ComplianceEvent)
            .where(ComplianceEvent.status == status)
        )
        or 0
        for status in ("violation", "compliant", "unclear")
    }
    count_buckets = db.scalar(select(func.count()).select_from(CountBucket)) or 0
    evidence_count = db.scalar(select(func.count()).select_from(EvidenceObject)) or 0
    enabled_schedules = (
        db.scalar(
            select(func.count())
            .select_from(ReportSchedule)
            .where(ReportSchedule.enabled.is_(True))
        )
        or 0
    )

    lines = [
        "# HELP kv_cameras_total Configured cameras by active state",
        "# TYPE kv_cameras_total gauge",
        f'kv_cameras_total{{active="true"}} {active_cams}',
        f'kv_cameras_total{{active="false"}} {inactive_cams}',
        "# HELP kv_compliance_events_total Persisted compliance events by status",
        "# TYPE kv_compliance_events_total gauge",
        f'kv_compliance_events_total{{status="violation"}} {event_counts["violation"]}',
        f'kv_compliance_events_total{{status="compliant"}} {event_counts["compliant"]}',
        f'kv_compliance_events_total{{status="unclear"}} {event_counts["unclear"]}',
        "# HELP kv_count_buckets_total Persisted count buckets",
        "# TYPE kv_count_buckets_total gauge",
        f"kv_count_buckets_total {count_buckets}",
        "# HELP kv_evidence_objects_total Active private evidence snapshots",
        "# TYPE kv_evidence_objects_total gauge",
        f"kv_evidence_objects_total {evidence_count}",
        "# HELP kv_report_schedules_enabled_total Enabled scheduled reports",
        "# TYPE kv_report_schedules_enabled_total gauge",
        f"kv_report_schedules_enabled_total {enabled_schedules}",
    ]
    return Response(
        content="\n".join(lines) + "\n",
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
