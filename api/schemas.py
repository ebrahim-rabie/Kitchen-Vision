from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class OrmModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SiteOut(OrmModel):
    id: int
    name: str
    timezone: str
    retention_days: int


class CameraOut(OrmModel):
    id: str
    site_id: int
    name: str
    active: bool
    resolution: str | None = None
    fps: float | None = None
    sampling_profile: str | None = None


class CameraIn(BaseModel):
    id: str
    site_id: int
    name: str
    rtsp_secret_ref: str | None = None
    active: bool = True
    resolution: str | None = None
    fps: float | None = None
    sampling_profile: str | None = None


class CameraPatch(BaseModel):
    name: str | None = None
    rtsp_secret_ref: str | None = None
    active: bool | None = None
    resolution: str | None = None
    fps: float | None = None
    sampling_profile: str | None = None


class CameraConfigIn(BaseModel):
    version: str
    rules: dict[str, object]
    effective_at: datetime | None = None
    active: bool = True


class CameraConfigOut(OrmModel):
    id: int
    camera_id: str
    version: str
    rules_json: str
    effective_at: datetime
    active: bool


class EventOut(OrmModel):
    id: str
    camera_id: str
    occurred_at: datetime
    track_id: str
    item: str
    status: str
    confidence: float
    model_version: str
    config_version: str
    evidence_key: str | None = None
    review_state: str


class ReviewIn(BaseModel):
    reviewer: str
    disposition: str
    reason: str | None = None


class CountEventOut(OrmModel):
    id: str
    camera_id: str
    occurred_at: datetime
    class_name: str
    mode: str
    direction: str
    count: int
    confidence: float


class CountSummary(OrmModel):
    camera_id: str
    class_name: str
    bucket_start: datetime
    count: int
    uncertain_count: int
    mode: str


class HealthOut(OrmModel):
    camera_id: str
    state: str
    occurred_at: datetime
    reason: str | None = None


class ScheduleIn(BaseModel):
    id: str
    owner: str
    recipient_ref: str
    timezone: str = "UTC"
    recurrence: str
    filters: dict[str, object] = {}
    enabled: bool = True
    channel: str = "email"


class ScheduleOut(OrmModel):
    id: str
    owner: str
    channel: str
    recipient_ref: str
    timezone: str
    recurrence: str
    filters_json: str
    enabled: bool


class SchedulePatch(BaseModel):
    enabled: bool | None = None
    recurrence: str | None = None
    timezone: str | None = None
    filters: dict[str, object] | None = None


class ComplianceEventIn(BaseModel):
    camera_id: str
    occurred_at: datetime
    track_id: str
    item: str
    status: Literal["compliant", "violation", "unclear"]
    confidence: float = Field(ge=0.0, le=1.0)
    model_version: str
    config_version: str
    idempotency_key: str
    evidence_key: str | None = None


class CameraHealthIn(BaseModel):
    camera_id: str
    state: Literal["online", "degraded", "offline"]
    occurred_at: datetime
    reason: str | None = None


class CountEventIn(BaseModel):
    camera_id: str
    occurred_at: datetime
    track_id: str
    class_name: str
    mode: Literal["line_crossing", "zone_entry", "zone_occupancy"]
    direction: str
    count: int = Field(ge=1)
    confidence: float = Field(ge=0.0, le=1.0)
    model_version: str
    config_version: str
    idempotency_key: str


class IngestResult(BaseModel):
    accepted: int
    duplicates: int


class Page(BaseModel, Generic[T]):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    items: list[T]
    total: int
    page: int
    page_size: int


class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=128)
    password: str = Field(min_length=6, max_length=256)
    role: Literal["viewer", "reviewer", "admin"] = "viewer"


class UserOut(OrmModel):
    id: int
    username: str
    role: str
    active: bool
    mfa_enabled: bool
    created_at: datetime


class ServiceTokenIn(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    scope: Literal["ingest", "scheduler", "readonly"] = "ingest"


class ServiceTokenOut(OrmModel):
    id: str
    name: str
    scope: str
    active: bool
    created_at: datetime
    last_used_at: datetime | None = None


class ServiceTokenCreatedOut(ServiceTokenOut):
    token: str


class AuditLogOut(OrmModel):
    id: int
    actor: str
    action: str
    target: str
    request_id: str | None = None
    occurred_at: datetime


class EvidenceOut(OrmModel):
    opaque_key: str
    event_id: str | None = None
    camera_id: str
    content_type: str
    byte_size: int
    sha256: str
    created_at: datetime
    expires_at: datetime


class ModelReleaseIn(BaseModel):
    id: str
    task: Literal["person_ppe", "person_ppe_region", "utensil"]
    version: str
    checksum: str
    metrics: dict[str, object] | None = None
    license: dict[str, object] | None = None


class ModelReleaseOut(OrmModel):
    id: str
    task: str
    version: str
    checksum: str
    status: str
    metrics_json: str | None = None
    license_json: str | None = None
    created_at: datetime


class ModelPromoteIn(BaseModel):
    target_status: Literal["shadow", "active"]
