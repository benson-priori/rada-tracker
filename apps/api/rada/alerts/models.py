from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

Severity = Literal["info", "warning", "critical"]
AlertStatus = Literal["open", "acknowledged", "resolved"]
Outcome = Literal["sent", "retry", "failed", "unknown", "parked"]

NOTICE_EXPIRY = timedelta(hours=72)
"""How long a notice may wait to be sent; the same as the procedures' default, checked by the wrapper tests."""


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
