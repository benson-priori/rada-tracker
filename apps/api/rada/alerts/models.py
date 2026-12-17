from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any, Literal
from uuid import UUID

Severity = Literal["info", "warning", "critical"]
AlertStatus = Literal["open", "acknowledged", "resolved"]
Outcome = Literal["sent", "retry", "failed", "unknown", "parked"]

NOTICE_EXPIRY = timedelta(hours=72)
"""How long a notice may wait to be sent; the same as the procedures' default, checked by the wrapper tests."""

IDLE_AT_TERMINUS = "idle_at_terminus"
TRACKER_SILENT = "tracker_silent"


@dataclass(frozen=True, slots=True)
class Alert:
    id: UUID
    tenant_id: UUID
    vehicle_id: UUID | None
    plate: str | None
    trip_id: UUID | None
    kind: str
    severity: str
    title: str
    body: str
    payload: dict[str, Any]
    status: str
    occurrences: int
    raised_at: datetime
    last_seen_at: datetime
    acknowledged_at: datetime | None
    acknowledged_by: UUID | None
    resolved_at: datetime | None
    resolved_by: UUID | None
    resolution_note: str | None

    @property
    def place(self) -> str | None:
        """The place the alert is about, for kinds that name one (`idle_at_terminus`: the terminus)."""
        value = self.payload.get("place")
        return value if isinstance(value, str) else None

    @property
    def since(self) -> datetime | None:
        """When the condition began: the end of the last trip for `idle_at_terminus`, the tracker's last report for
        `tracker_silent`. None for kinds that keep no such time, or for a value that is not a timestamp."""
        value = self.payload.get("since")
        if not isinstance(value, str):
            return None
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None

    @property
    def reason(self) -> str | None:
        """Why the condition began, when it is known: `power_lost` for a `tracker_silent` whose last report came
        without the vehicle's power. None when it is not known."""
        value = self.payload.get("reason")
        return value if isinstance(value, str) else None


@dataclass(frozen=True, slots=True)
class AlertSwitch:
    """One alert kind a member may turn off for themselves, and whether it is on."""

    kind: str
    enabled: bool


@dataclass(frozen=True, slots=True)
class AlertRules:
    """The staff-set thresholds of the rule jobs, one versioned row. `tracker_silent` fires after
    `tracker_silent_minutes` without a report while the engine ran, `tracker_parked_minutes` while parked, and says
    the tracker lost power when its last report read under `tracker_power_lost_volts` of outside power.
    `idle_at_terminus` fires when a vehicle has stood at the terminus its last trip ended at for longer than
    `idle_factor_pct` percent of that terminus's usual wait, and at least `idle_min_minutes`. The usual wait is the
    median of the waits there over `idle_lookback_days`, and it counts only once `idle_min_samples` waits are known.
    It fires only between `idle_day_start` and `idle_day_end`, Nairobi time."""

    version: int
    tracker_silent_minutes: int
    tracker_parked_minutes: int
    tracker_power_lost_volts: int
    idle_factor_pct: int
    idle_min_minutes: int
    idle_min_samples: int
    idle_lookback_days: int
    idle_day_start: time
    idle_day_end: time
    updated_at: datetime
    updated_by: UUID | None

    @property
    def silent_for(self) -> timedelta:
        return timedelta(minutes=self.tracker_silent_minutes)

    @property
    def parked_for(self) -> timedelta:
        return timedelta(minutes=self.tracker_parked_minutes)


@dataclass(frozen=True, slots=True)
class AlertFilter:
    status: AlertStatus | None = None
    kind: str | None = None
    vehicle: UUID | None = None
    since: datetime | None = None
    before_at: datetime | None = None
    before_id: UUID | None = None
    limit: int | None = None

    def after(self, last: Alert) -> "AlertFilter":
        """The next page: alerts strictly before the last one of this page."""
        return AlertFilter(self.status, self.kind, self.vehicle, self.since, last.raised_at, last.id, self.limit)


@dataclass(frozen=True, slots=True)
class Notification:
    id: int
    tenant_id: UUID
    alert_id: UUID | None
    user_id: UUID
    channel: str
    template: str
    severity: str
    status: str
    attempts: int
    last_error: str | None
    created_at: datetime
    not_before: datetime | None
    expires_at: datetime
    sent_at: datetime | None
    delivery: str | None
    delivery_reason: str | None
    delivery_at: datetime | None


@dataclass(frozen=True, slots=True)
class Claimed:
    """A notification this worker holds a lease on. `destination` is the recipient's phone, returned for the send
    and never stored, so it is kept out of `repr` and therefore out of logs and tracebacks. `claim_token` names this
    claim to `begin_send` and `mark`; a claim taken back and claimed again gets a new one."""

    id: int
    tenant_id: UUID
    user_id: UUID
    channel: str
    template: str
    params: dict[str, Any]
    attempts: int
    alert_id: UUID | None
    idempotency_key: str
    destination: str = field(repr=False)
    claim_token: int = field(repr=False)


@dataclass(frozen=True, slots=True)
class Raised:
    alert_id: UUID
    is_new: bool
    notifications: int


@dataclass(frozen=True, slots=True)
class Enqueued:
    notification_id: int
    status: str
    is_new: bool


@dataclass(frozen=True, slots=True)
class Sweep:
    requeued: int
    unknown: int
    expired: int


@dataclass(frozen=True, slots=True)
class PaymentAlertRun:
    no_payment: int
    low_payment: int
    target_missing: int
    waiting: int


@dataclass(frozen=True, slots=True)
class TrackerSilentRun:
    raised: int
    considered: int


@dataclass(frozen=True, slots=True)
class IdleRun:
    raised: int
    considered: int
    resolved: int


@dataclass(frozen=True, slots=True)
class Pruned:
    notifications: int
    reservations: int
    reports: int


@dataclass(frozen=True, slots=True)
class PushReceiptDue:
    notification_id: int
    ticket: str


@dataclass(frozen=True, slots=True)
class PushReceiptRecorded:
    result: str
    notification_id: int | None
    token_disabled: bool


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    day: date
    budget_cents: int
    message_cap: int
    spent_cents: int
    messages: int
    reserved_cents: int
    reserved_count: int
    refused: int
    notice_share_pct: int
    otp_spent_cents: int
    otp_messages: int
    otp_reserved_cents: int
    otp_reserved_count: int
    otp_share_pct: int
    security_reserve_pct: int
    security_reserve_cents: int
    security_reserve_messages: int

    @property
    def notice_spent_cents(self) -> int:
        return self.spent_cents - self.otp_spent_cents

    @property
    def notice_messages(self) -> int:
        return self.messages - self.otp_messages
