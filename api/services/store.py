import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.auth.tokens import (
    generate_service_token,
    hash_password,
    hash_service_token,
    verify_password,
)
from api.config import settings
from api.db.models import (
    AuditLog,
    Camera,
    CameraConfig,
    CameraHealthEvent,
    ComplianceEvent,
    CountBucket,
    CountEvent,
    EvidenceObject,
    ModelRelease,
    ReportSchedule,
    ReviewFeedback,
    ServiceToken,
    Site,
    User,
)
from api.schemas import (
    CameraConfigIn,
    CameraHealthIn,
    CameraIn,
    CameraPatch,
    ComplianceEventIn,
    CountEventIn,
    CountSummary,
    ModelReleaseIn,
    ScheduleIn,
    SchedulePatch,
    ServiceTokenIn,
    UserIn,
)
from worker.logic.ids import idempotency_key


def seed_demo_users(db: Session) -> None:
    if db.scalar(select(func.count()).select_from(User)):
        return
    now = datetime.now(timezone.utc).replace(microsecond=0)
    demo_users = (
        ("admin", "admin123", "admin"),
        ("reviewer", "reviewer123", "reviewer"),
        ("viewer", "viewer123", "viewer"),
    )
    for username, password, role in demo_users:
        db.add(
            User(
                username=username,
                password_hash=hash_password(password),
                role=role,
                active=True,
                mfa_enabled=False,
                created_at=now,
            )
        )
    db.commit()


def seed_demo_data(db: Session) -> None:
    seed_demo_users(db)
    if db.scalar(select(func.count()).select_from(Site)):
        return

    site = Site(name="Main site", timezone="UTC", retention_days=30)
    db.add(site)
    db.flush()

    camera = Camera(
        id="cam-pilot-01",
        site_id=site.id,
        name="Pilot prep station",
        rtsp_secret_ref="KV_CAM_PILOT_01_RTSP",
        active=True,
        resolution="1280x720",
        fps=15.0,
        sampling_profile="pilot-v1",
    )
    db.add(camera)
    db.flush()

    now = datetime.now(timezone.utc).replace(microsecond=0)
    db.add(
        CameraConfig(
            camera_id=camera.id,
            version="rules-v1",
            rules_json='{"counting": {"cup": {"mode": "line_crossing"}}}',
            effective_at=now - timedelta(days=1),
            active=True,
        )
    )
    db.add(
        ModelRelease(
            id="person-ppe-v1",
            task="person_ppe",
            version="v1",
            checksum="demo-checksum",
            status="shadow",
            created_at=now - timedelta(days=1),
        )
    )

    event_specs = [
        ("gloves", "violation", -3600, 0.91),
        ("hair_cover", "compliant", -3500, 0.96),
        ("gloves", "violation", -1800, 0.89),
        ("mask", "unclear", -900, 0.44),
    ]
    for item, status, offset, confidence in event_specs:
        occurred_at = now + timedelta(seconds=offset)
        db.add(
            ComplianceEvent(
                id=idempotency_key(camera.id, "person-1", item, status, occurred_at.isoformat()),
                camera_id=camera.id,
                occurred_at=occurred_at,
                track_id="person-1",
                item=item,
                status=status,
                confidence=confidence,
                model_version="mock-person-ppe-v1",
                config_version="rules-v1",
                evidence_key=f"evidence/{camera.id}/{item}/{int(occurred_at.timestamp())}.jpg",
                review_state="pending",
                created_at=now,
            )
        )

    for index, (class_name, offset) in enumerate((("cup", -3600), ("cup", -1800), ("plate", -900))):
        occurred_at = now + timedelta(seconds=offset)
        db.add(
            CountEvent(
                id=idempotency_key(camera.id, f"{class_name}-{index}", class_name, offset),
                camera_id=camera.id,
                occurred_at=occurred_at,
                track_id=f"{class_name}-{index}",
                class_name=class_name,
                mode="line_crossing",
                direction="positive",
                count=1,
                confidence=0.9,
                model_version="mock-utensil-v1",
                config_version="rules-v1",
            )
        )

    bucket_specs = (("cup", -3600, 1), ("cup", -1800, 1), ("plate", -900, 1))
    for class_name, bucket_offset, count in bucket_specs:
        db.add(
            CountBucket(
                camera_id=camera.id,
                bucket_start=now + timedelta(seconds=bucket_offset),
                class_name=class_name,
                mode="line_crossing",
                count=count,
                uncertain_count=0,
            )
        )

    db.add(
        CameraHealthEvent(
            camera_id=camera.id,
            state="online",
            reason="demo seed",
            occurred_at=now,
        )
    )
    db.commit()


def list_sites(db: Session) -> list[Site]:
    return list(db.scalars(select(Site).order_by(Site.id)))


def list_cameras(db: Session, site_id: int | None, status: str | None) -> list[Camera]:
    query = select(Camera)
    if site_id is not None:
        query = query.where(Camera.site_id == site_id)
    if status == "active":
        query = query.where(Camera.active.is_(True))
    elif status == "inactive":
        query = query.where(Camera.active.is_(False))
    return list(db.scalars(query.order_by(Camera.id)))


def create_camera(
    db: Session,
    payload: CameraIn,
    actor: str = "system",
    request_id: str | None = None,
) -> Camera:
    if db.get(Site, payload.site_id) is None:
        raise ValueError(f"Unknown site: {payload.site_id}")
    if db.get(Camera, payload.id) is not None:
        raise FileExistsError(f"Camera already exists: {payload.id}")
    camera = Camera(
        id=payload.id,
        site_id=payload.site_id,
        name=payload.name,
        rtsp_secret_ref=payload.rtsp_secret_ref,
        active=payload.active,
        resolution=payload.resolution,
        fps=payload.fps,
        sampling_profile=payload.sampling_profile,
    )
    db.add(camera)
    db.add(
        AuditLog(
            actor=actor,
            action="create_camera",
            target=payload.id,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(camera)
    return camera


def update_camera(
    db: Session,
    camera_id: str,
    payload: CameraPatch,
    actor: str = "system",
    request_id: str | None = None,
) -> Camera | None:
    camera = db.get(Camera, camera_id)
    if camera is None:
        return None
    updates = payload.model_dump(exclude_unset=True)
    for field_name, value in updates.items():
        setattr(camera, field_name, value)
    db.add(
        AuditLog(
            actor=actor,
            action="update_camera",
            target=camera_id,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(camera)
    return camera


def list_camera_configs(db: Session, camera_id: str) -> list[CameraConfig] | None:
    if db.get(Camera, camera_id) is None:
        return None
    query = (
        select(CameraConfig)
        .where(CameraConfig.camera_id == camera_id)
        .order_by(CameraConfig.effective_at.desc(), CameraConfig.id.desc())
    )
    return list(db.scalars(query))


def create_camera_config(
    db: Session,
    camera_id: str,
    payload: CameraConfigIn,
    actor: str = "system",
    request_id: str | None = None,
) -> CameraConfig | None:
    if db.get(Camera, camera_id) is None:
        return None
    if payload.active:
        existing_active = db.scalars(
            select(CameraConfig).where(
                CameraConfig.camera_id == camera_id,
                CameraConfig.active.is_(True),
            )
        )
        for row in existing_active:
            row.active = False
    config = CameraConfig(
        camera_id=camera_id,
        version=payload.version,
        rules_json=json.dumps(payload.rules),
        effective_at=payload.effective_at or datetime.now(timezone.utc),
        active=payload.active,
    )
    db.add(config)
    db.add(
        AuditLog(
            actor=actor,
            action="create_camera_config",
            target=f"{camera_id}:{payload.version}",
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(config)
    return config


def list_events(
    db: Session,
    site_id: int | None,
    camera_id: str | None,
    item: str | None,
    status: str | None,
    start: datetime | None,
    end: datetime | None,
    page: int,
    page_size: int,
) -> tuple[list[ComplianceEvent], int]:
    query = select(ComplianceEvent).join(Camera, ComplianceEvent.camera_id == Camera.id)
    if site_id is not None:
        query = query.where(Camera.site_id == site_id)
    if camera_id:
        query = query.where(ComplianceEvent.camera_id == camera_id)
    if item:
        query = query.where(ComplianceEvent.item == item)
    if status:
        query = query.where(ComplianceEvent.status == status)
    if start:
        query = query.where(ComplianceEvent.occurred_at >= start)
    if end:
        query = query.where(ComplianceEvent.occurred_at <= end)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(ComplianceEvent.occurred_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(rows), total


def get_event(db: Session, event_id: str) -> ComplianceEvent | None:
    return db.get(ComplianceEvent, event_id)


def review_event(
    db: Session,
    event_id: str,
    reviewer: str,
    disposition: str,
    reason: str | None,
    request_id: str | None = None,
) -> ComplianceEvent | None:
    event = get_event(db, event_id)
    if event is None:
        return None
    event.review_state = "reviewed"
    db.add(
        ReviewFeedback(
            event_id=event_id,
            reviewer=reviewer,
            disposition=disposition,
            reason=reason,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.add(
        AuditLog(
            actor=reviewer,
            action="review_event",
            target=event_id,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(event)
    return event


def list_count_buckets(
    db: Session,
    site_id: int | None,
    camera_id: str | None,
    class_name: str | None,
    start: datetime | None,
    end: datetime | None,
) -> list[CountBucket]:
    query = select(CountBucket).join(Camera, CountBucket.camera_id == Camera.id)
    if site_id is not None:
        query = query.where(Camera.site_id == site_id)
    if camera_id:
        query = query.where(CountBucket.camera_id == camera_id)
    if class_name:
        query = query.where(CountBucket.class_name == class_name)
    if start:
        query = query.where(CountBucket.bucket_start >= start)
    if end:
        query = query.where(CountBucket.bucket_start <= end)
    return list(db.scalars(query.order_by(CountBucket.bucket_start.asc())))


def list_camera_health(db: Session, camera_id: str | None) -> list[CameraHealthEvent]:
    query = select(CameraHealthEvent)
    if camera_id:
        query = query.where(CameraHealthEvent.camera_id == camera_id)
    return list(db.scalars(query.order_by(CameraHealthEvent.occurred_at.desc()).limit(100)))


def list_schedules(db: Session) -> list[ReportSchedule]:
    return list(db.scalars(select(ReportSchedule).order_by(ReportSchedule.id)))


def parse_bucket_minutes(bucket: str | None) -> int | None:
    if bucket is None or not bucket.strip():
        return None
    spec = bucket.strip().lower()
    if spec.endswith("m") and spec[:-1].isdigit():
        minutes = int(spec[:-1])
    elif spec.endswith("h") and spec[:-1].isdigit():
        minutes = int(spec[:-1]) * 60
    elif spec.endswith("d") and spec[:-1].isdigit():
        minutes = int(spec[:-1]) * 1440
    elif spec.isdigit():
        minutes = int(spec)
    else:
        raise ValueError(f"Invalid bucket interval: {bucket}")
    if minutes <= 0:
        raise ValueError(f"Bucket interval must be positive: {bucket}")
    return minutes


def floor_to_bucket(timestamp: datetime, bucket_minutes: int) -> datetime:
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    epoch_seconds = int(timestamp.timestamp())
    bucket_seconds = bucket_minutes * 60
    floored = (epoch_seconds // bucket_seconds) * bucket_seconds
    return datetime.fromtimestamp(floored, tz=timezone.utc)


def rebucket_counts(rows: list[CountBucket], bucket_minutes: int) -> list[CountSummary]:
    grouped: dict[tuple[str, str, str, datetime], CountSummary] = {}
    for row in rows:
        bucket_start = floor_to_bucket(row.bucket_start, bucket_minutes)
        key = (row.camera_id, row.class_name, row.mode, bucket_start)
        if key not in grouped:
            grouped[key] = CountSummary(
                camera_id=row.camera_id,
                class_name=row.class_name,
                bucket_start=bucket_start,
                count=row.count,
                uncertain_count=row.uncertain_count,
                mode=row.mode,
            )
        else:
            grouped[key].count += row.count
            grouped[key].uncertain_count += row.uncertain_count
    return sorted(
        grouped.values(),
        key=lambda item: (item.bucket_start, item.camera_id, item.class_name),
    )


def create_schedule(
    db: Session,
    payload: ScheduleIn,
    actor: str = "system",
    request_id: str | None = None,
) -> ReportSchedule:
    if db.get(ReportSchedule, payload.id) is not None:
        raise FileExistsError(f"Schedule already exists: {payload.id}")
    schedule = ReportSchedule(
        id=payload.id,
        owner=payload.owner,
        channel=payload.channel,
        recipient_ref=payload.recipient_ref,
        timezone=payload.timezone,
        recurrence=payload.recurrence,
        filters_json=json.dumps(payload.filters),
        enabled=payload.enabled,
    )
    db.add(schedule)
    db.add(
        AuditLog(
            actor=actor,
            action="create_schedule",
            target=payload.id,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(schedule)
    return schedule


def patch_schedule(
    db: Session,
    schedule_id: str,
    payload: SchedulePatch,
    actor: str = "system",
    request_id: str | None = None,
) -> ReportSchedule | None:
    schedule = db.get(ReportSchedule, schedule_id)
    if schedule is None:
        return None
    if payload.enabled is not None:
        schedule.enabled = payload.enabled
    if payload.recurrence is not None:
        schedule.recurrence = payload.recurrence
    if payload.timezone is not None:
        schedule.timezone = payload.timezone
    if payload.filters is not None:
        schedule.filters_json = json.dumps(payload.filters)
    db.add(
        AuditLog(
            actor=actor,
            action="patch_schedule",
            target=schedule_id,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(schedule)
    return schedule


def ingest_camera_health(db: Session, payload: CameraHealthIn) -> CameraHealthEvent:
    if db.get(Camera, payload.camera_id) is None:
        raise ValueError(f"Unknown camera: {payload.camera_id}")
    event = CameraHealthEvent(
        camera_id=payload.camera_id,
        state=payload.state,
        reason=payload.reason,
        occurred_at=payload.occurred_at,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def ingest_compliance_event(
    db: Session, payload: ComplianceEventIn
) -> tuple[ComplianceEvent, bool]:
    if db.get(Camera, payload.camera_id) is None:
        raise ValueError(f"Unknown camera: {payload.camera_id}")
    existing = db.get(ComplianceEvent, payload.idempotency_key)
    if existing is not None:
        return existing, False
    event = ComplianceEvent(
        id=payload.idempotency_key,
        camera_id=payload.camera_id,
        occurred_at=payload.occurred_at,
        track_id=payload.track_id,
        item=payload.item,
        status=payload.status,
        confidence=payload.confidence,
        model_version=payload.model_version,
        config_version=payload.config_version,
        evidence_key=payload.evidence_key,
        review_state="pending",
        created_at=datetime.now(timezone.utc),
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event, True


def ingest_count_event(db: Session, payload: CountEventIn) -> tuple[CountEvent, bool]:
    if db.get(Camera, payload.camera_id) is None:
        raise ValueError(f"Unknown camera: {payload.camera_id}")
    existing = db.get(CountEvent, payload.idempotency_key)
    if existing is not None:
        return existing, False
    event = CountEvent(
        id=payload.idempotency_key,
        camera_id=payload.camera_id,
        occurred_at=payload.occurred_at,
        track_id=payload.track_id,
        class_name=payload.class_name,
        mode=payload.mode,
        direction=payload.direction,
        count=payload.count,
        confidence=payload.confidence,
        model_version=payload.model_version,
        config_version=payload.config_version,
    )
    bucket_start = floor_to_bucket(payload.occurred_at, settings.COUNT_BUCKET_MINUTES)
    bucket = db.scalar(
        select(CountBucket).where(
            CountBucket.camera_id == payload.camera_id,
            CountBucket.bucket_start == bucket_start,
            CountBucket.class_name == payload.class_name,
            CountBucket.mode == payload.mode,
        )
    )
    if bucket is None:
        bucket = CountBucket(
            camera_id=payload.camera_id,
            bucket_start=bucket_start,
            class_name=payload.class_name,
            mode=payload.mode,
            count=payload.count,
            uncertain_count=1 if payload.confidence < 0.6 else 0,
        )
    else:
        bucket.count += payload.count
        if payload.confidence < 0.6:
            bucket.uncertain_count += 1
    db.add(event)
    db.add(bucket)
    db.commit()
    db.refresh(event)
    return event, True


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.username == username, User.active.is_(True)))
    if user is None or not verify_password(password, user.password_hash):
        return None
    return user


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id)))


def create_user(
    db: Session,
    payload: UserIn,
    actor: str = "system",
    request_id: str | None = None,
) -> User:
    existing = db.scalar(select(User).where(User.username == payload.username))
    if existing is not None:
        raise FileExistsError(f"User already exists: {payload.username}")
    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        role=payload.role,
        active=True,
        mfa_enabled=False,
        created_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.add(
        AuditLog(
            actor=actor,
            action="create_user",
            target=payload.username,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(user)
    return user


def list_service_tokens(db: Session) -> list[ServiceToken]:
    return list(db.scalars(select(ServiceToken).order_by(ServiceToken.created_at.desc())))


def create_service_token(
    db: Session,
    payload: ServiceTokenIn,
    actor: str = "system",
    request_id: str | None = None,
) -> tuple[ServiceToken, str]:
    raw_token = generate_service_token()
    token_id = idempotency_key("svc", payload.name, datetime.now(timezone.utc).isoformat())[:24]
    row = ServiceToken(
        id=token_id,
        name=payload.name,
        token_hash=hash_service_token(raw_token),
        scope=payload.scope,
        active=True,
        created_at=datetime.now(timezone.utc),
        last_used_at=None,
    )
    db.add(row)
    db.add(
        AuditLog(
            actor=actor,
            action="create_service_token",
            target=f"{token_id}:{payload.name}",
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(row)
    return row, raw_token


def revoke_service_token(
    db: Session,
    token_id: str,
    actor: str = "system",
    request_id: str | None = None,
) -> ServiceToken | None:
    row = db.get(ServiceToken, token_id)
    if row is None:
        return None
    row.active = False
    db.add(
        AuditLog(
            actor=actor,
            action="revoke_service_token",
            target=token_id,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(row)
    return row


def log_audit(
    db: Session,
    actor: str,
    action: str,
    target: str,
    request_id: str | None = None,
) -> None:
    db.add(
        AuditLog(
            actor=actor,
            action=action,
            target=target,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()


def list_audit_logs(
    db: Session,
    actor: str | None = None,
    action: str | None = None,
    limit: int = 100,
) -> list[AuditLog]:
    query = select(AuditLog)
    if actor:
        query = query.where(AuditLog.actor == actor)
    if action:
        query = query.where(AuditLog.action == action)
    ordered = query.order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc()).limit(limit)
    return list(db.scalars(ordered))


def get_evidence_object(db: Session, opaque_key: str) -> EvidenceObject | None:
    return db.get(EvidenceObject, opaque_key)


def list_model_releases(
    db: Session, task: str | None = None, status_filter: str | None = None
) -> list[ModelRelease]:
    query = select(ModelRelease)
    if task:
        query = query.where(ModelRelease.task == task)
    if status_filter:
        query = query.where(ModelRelease.status == status_filter)
    return list(db.scalars(query.order_by(ModelRelease.created_at.desc())))


def register_model_release(
    db: Session,
    payload: ModelReleaseIn,
    actor: str = "system",
    request_id: str | None = None,
) -> ModelRelease:
    if db.get(ModelRelease, payload.id) is not None:
        raise FileExistsError(f"Model release already exists: {payload.id}")
    row = ModelRelease(
        id=payload.id,
        task=payload.task,
        version=payload.version,
        checksum=payload.checksum,
        status="candidate",
        metrics_json=json.dumps(payload.metrics) if payload.metrics is not None else None,
        license_json=json.dumps(payload.license) if payload.license is not None else None,
        created_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.add(
        AuditLog(
            actor=actor,
            action="register_model_release",
            target=payload.id,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(row)
    return row


def promote_model_release(
    db: Session,
    model_id: str,
    target_status: str,
    actor: str = "system",
    request_id: str | None = None,
) -> ModelRelease | None:
    row = db.get(ModelRelease, model_id)
    if row is None:
        return None
    if target_status == "active" and row.status not in ("shadow", "active", "superseded"):
        raise ValueError("Model must pass shadow stage before promotion to active")
    if target_status == "active":
        current_active = db.scalars(
            select(ModelRelease).where(
                ModelRelease.task == row.task,
                ModelRelease.status == "active",
                ModelRelease.id != row.id,
            )
        )
        for prior in current_active:
            prior.status = "superseded"
    row.status = target_status
    db.add(
        AuditLog(
            actor=actor,
            action=f"promote_model_{target_status}",
            target=model_id,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(row)
    return row


def rollback_model_release(
    db: Session,
    target_model_id: str,
    actor: str = "system",
    request_id: str | None = None,
) -> ModelRelease | None:
    target = db.get(ModelRelease, target_model_id)
    if target is None:
        return None
    current_active = db.scalars(
        select(ModelRelease).where(
            ModelRelease.task == target.task,
            ModelRelease.status == "active",
            ModelRelease.id != target.id,
        )
    )
    for active in current_active:
        active.status = "rolled_back"
    target.status = "active"
    db.add(
        AuditLog(
            actor=actor,
            action="rollback_model_release",
            target=target_model_id,
            request_id=request_id,
            occurred_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    db.refresh(target)
    return target
