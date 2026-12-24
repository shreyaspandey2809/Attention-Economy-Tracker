from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from attention_tracker.schema.raw_event import RawEvent

MAX_EVENTS_PER_BATCH = 5000
# Older covered time is clamped off (not rejected, so a long-offline phone is never stuck).
MAX_COVERAGE_AGE = timedelta(days=90)

UsageAccess = Literal["granted", "not_granted", "revoked"]


class EventBatch(BaseModel):
    events: list[RawEvent] = Field(..., max_length=MAX_EVENTS_PER_BATCH)

    model_config = {"extra": "forbid"}


class IngestResult(BaseModel):
    accepted: int
    duplicates: int
    # Events timestamped while consent was withdrawn: discarded, do not resend.
    dropped_withdrawn: int = 0


class ConsentResult(BaseModel):
    user_id: str
    consent_at: str


class SasSvRequest(BaseModel):
    # Only the 10-60 total is accepted: no item wording, no per-item answers.
    sas_sv_total: int = Field(..., ge=10, le=60)

    model_config = {"extra": "forbid"}


class SasSvResult(BaseModel):
    user_id: str
    sas_sv_total: int
    collected_at: str


class DailyScore(BaseModel):
    day: str
    total_time_sec: float
    heuristic_score: float
    distraction_score: float
    addiction_model_score: float | None
    distraction_model_score: float | None
    is_complete: bool
    max_gap_hours: float
    completeness_reason: str
    coverage: str = "unknown"


class CoverageDayOut(BaseModel):
    day: str
    coverage: str


class CollectionStatus(BaseModel):
    usage_access: str | None = None
    last_heartbeat_at: str | None = None
    pending_sessions: int | None = None
    app_version: str | None = None


class MeResponse(BaseModel):
    user_id: str
    device_id: str
    consent_at: str | None
    consent_withdrawn_at: str | None
    server_time: str


class WithdrawResult(BaseModel):
    user_id: str
    consent_withdrawn_at: str


class HeartbeatRequest(BaseModel):
    usage_access: UsageAccess
    app_version: str = Field(..., min_length=1, max_length=64)
    pending_sessions: int = Field(..., ge=0, le=1_000_000)
    tz_offset_minutes: int = Field(..., ge=-720, le=840)
    covered_from: AwareDatetime | None = None
    covered_until: AwareDatetime | None = None

    model_config = {"extra": "forbid"}

    @model_validator(mode="after")
    def interval_is_coherent(self) -> "HeartbeatRequest":
        if (self.covered_from is None) != (self.covered_until is None):
            raise ValueError("covered_from and covered_until must be sent together")
        if self.covered_from is not None:
            if self.usage_access != "granted":
                raise ValueError("a covered interval requires usage_access 'granted'")
            if self.covered_until < self.covered_from:
                raise ValueError("covered_until must not be before covered_from")
        return self

    def clamped_interval(self, now: datetime) -> tuple[datetime | None, datetime | None]:
        """The interval limited to [now - MAX_COVERAGE_AGE, now], in UTC; (None, None) if empty."""
        if self.covered_from is None or self.covered_until is None:
            return None, None
        start = max(self.covered_from.astimezone(timezone.utc), now - MAX_COVERAGE_AGE)
        end = min(self.covered_until.astimezone(timezone.utc), now)
        return (start, end) if end > start else (None, None)


class HeartbeatResult(BaseModel):
    received_at: str


class AppScore(BaseModel):
    day: str
    package_name: str
    category: str
    total_time_sec: float
    session_count: int
    heuristic_score: float
    distraction_score: float
    addiction_model_score: float | None
    distraction_model_score: float | None
    addiction_model_version: str | None
    distraction_model_version: str | None


class ScoresResponse(BaseModel):
    user_id: str
    scoring_status: str
    scoring_message: str
    model_versions: dict[str, str]
    daily: list[DailyScore]
    apps: list[AppScore]
    collection: CollectionStatus = Field(default_factory=CollectionStatus)
    coverage: list[CoverageDayOut] = Field(default_factory=list)


class ModelInfo(BaseModel):
    kind: str
    version: str
    created_at: str | None
    target: str | None
    test_r_squared: float | None
    caveat: str | None


class ModelsResponse(BaseModel):
    models: list[ModelInfo]


class HealthResponse(BaseModel):
    status: str
    schema_version: int
