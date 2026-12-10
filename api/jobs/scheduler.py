import csv
import io
import json
import os
import smtplib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.db.models import AuditLog, ReportSchedule
from api.db.session import SessionLocal
from api.services import store

_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


@dataclass(frozen=True)
class RenderedReport:
    schedule_id: str
    recipients: tuple[str, ...]
    subject: str
    body: str
    csv_attachment: str
    filename: str


class EmailSender(Protocol):
    def send(self, report: RenderedReport) -> None: ...


class InMemoryEmailSender:
    def __init__(self) -> None:
        self.sent: list[RenderedReport] = []

    def send(self, report: RenderedReport) -> None:
        self.sent.append(report)


class SmtpEmailSender:
    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        username: str | None = None,
        password: str | None = None,
        sender_address: str | None = None,
        use_tls: bool = True,
    ) -> None:
        self.host: str = host or os.getenv("SMTP_HOST") or "localhost"
        self.port: int = port or int(os.getenv("SMTP_PORT", "587"))
        self.username = username or os.getenv("SMTP_USERNAME")
        self.password = password or os.getenv("SMTP_PASSWORD")
        self.sender_address: str = (
            sender_address or os.getenv("SMTP_FROM") or "kitchen-vision@localhost"
        )
        self.use_tls = use_tls

    def send(self, report: RenderedReport) -> None:
        msg = EmailMessage()
        msg["Subject"] = report.subject
        msg["From"] = self.sender_address
        msg["To"] = ", ".join(report.recipients)
        msg.set_content(report.body)
        msg.add_attachment(
            report.csv_attachment.encode("utf-8"),
            maintype="text",
            subtype="csv",
            filename=report.filename,
        )
        with smtplib.SMTP(self.host, self.port, timeout=15) as smtp:
            if self.use_tls:
                smtp.starttls()
            if self.username and self.password:
                smtp.login(self.username, self.password)
            smtp.send_message(msg)


def _resolve_tz(tz_name: str) -> timezone | ZoneInfo:
    if tz_name.upper() == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return timezone.utc


def next_run_at(
    recurrence: str,
    tz_name: str = "UTC",
    after: datetime | None = None,
) -> datetime:
    base_utc = after or datetime.now(timezone.utc)
    if base_utc.tzinfo is None:
        base_utc = base_utc.replace(tzinfo=timezone.utc)
    tz = _resolve_tz(tz_name)
    local_now = base_utc.astimezone(tz)
    spec = recurrence.strip().lower()

    if spec == "hourly":
        nxt = local_now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        return nxt.astimezone(timezone.utc)

    if spec.startswith("daily@"):
        hour_str, min_str = spec.split("@", 1)[1].split(":", 1)
        candidate = local_now.replace(
            hour=int(hour_str), minute=int(min_str), second=0, microsecond=0
        )
        if candidate <= local_now:
            candidate += timedelta(days=1)
        return candidate.astimezone(timezone.utc)

    if spec.startswith("weekly@"):
        parts = spec.split("@")
        if len(parts) == 3 and parts[1] in _WEEKDAYS:
            target_wd = _WEEKDAYS[parts[1]]
            hour_str, min_str = parts[2].split(":", 1)
        else:
            target_wd = 0
            hour_str, min_str = parts[-1].split(":", 1)
        days_ahead = (target_wd - local_now.weekday()) % 7
        candidate = (local_now + timedelta(days=days_ahead)).replace(
            hour=int(hour_str), minute=int(min_str), second=0, microsecond=0
        )
        if candidate <= local_now:
            candidate += timedelta(days=7)
        return candidate.astimezone(timezone.utc)

    raise ValueError(f"Unsupported recurrence specification: {recurrence}")


def _window_key(schedule: ReportSchedule, now_utc: datetime) -> str:
    tz = _resolve_tz(schedule.timezone)
    local_dt = now_utc.astimezone(tz)
    spec = schedule.recurrence.strip().lower()
    if spec == "hourly":
        return local_dt.strftime("%Y-%m-%dT%H")
    return local_dt.strftime("%Y-%m-%d")


def _already_sent(db: Session, schedule_id: str, window: str) -> bool:
    target = f"{schedule_id}:{window}"
    row = db.scalar(
        select(AuditLog).where(
            AuditLog.action == "send_scheduled_report",
            AuditLog.target == target,
        )
    )
    return row is not None


def _render_report(
    db: Session,
    schedule: ReportSchedule,
    now_utc: datetime,
    recipients: tuple[str, ...],
) -> RenderedReport:
    filters = json.loads(schedule.filters_json or "{}")
    start = now_utc - timedelta(days=1)
    rows, total = store.list_events(
        db=db,
        site_id=filters.get("site_id"),
        camera_id=filters.get("camera_id"),
        item=filters.get("item"),
        status=filters.get("status"),
        start=start,
        end=now_utc,
        page=1,
        page_size=10000,
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["id", "camera_id", "occurred_at", "item", "status", "confidence", "review_state"]
    )
    for row in rows:
        writer.writerow(
            [
                row.id,
                row.camera_id,
                row.occurred_at.isoformat(),
                row.item,
                row.status,
                f"{row.confidence:.3f}",
                row.review_state,
            ]
        )
    violations = sum(1 for r in rows if r.status == "violation")
    unclear = sum(1 for r in rows if r.status == "unclear")
    body = (
        f"Kitchen Vision scheduled report ({schedule.id})\n"
        f"Window (UTC): {start.isoformat()} to {now_utc.isoformat()}\n"
        f"Total events: {total} | Violations: {violations} | Unclear: {unclear}\n"
    )
    return RenderedReport(
        schedule_id=schedule.id,
        recipients=recipients,
        subject=f"[Kitchen Vision] Report {schedule.id} ({now_utc.strftime('%Y-%m-%d')})",
        body=body,
        csv_attachment=buf.getvalue(),
        filename=f"{schedule.id}-{now_utc.strftime('%Y%m%d')}.csv",
    )


def run_pending_schedules(
    db: Session | None = None,
    now: datetime | None = None,
    sender: EmailSender | None = None,
    force: bool = False,
) -> list[str]:
    owns_session = db is None
    session = db if db is not None else SessionLocal()
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    mailer = sender or SmtpEmailSender()
    dispatched: list[str] = []

    try:
        schedules = [s for s in store.list_schedules(session) if s.enabled and s.channel == "email"]
        for schedule in schedules:
            window = _window_key(schedule, now_utc)
            if _already_sent(session, schedule.id, window):
                continue
            if not force:
                # Check if scheduled time falls within the last 15 minutes
                prev_due = next_run_at(
                    schedule.recurrence,
                    schedule.timezone,
                    after=now_utc - timedelta(minutes=15),
                )
                if prev_due > now_utc:
                    continue

            raw_recipients = os.getenv(schedule.recipient_ref, "").strip()
            recipients = tuple(r.strip() for r in raw_recipients.split(",") if r.strip())
            if not recipients:
                continue

            report = _render_report(session, schedule, now_utc, recipients)
            mailer.send(report)
            store.log_audit(
                session,
                actor="svc:scheduler",
                action="send_scheduled_report",
                target=f"{schedule.id}:{window}",
            )
            dispatched.append(schedule.id)
    finally:
        if owns_session:
            session.close()

    return dispatched
