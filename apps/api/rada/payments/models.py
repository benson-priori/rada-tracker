from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

InboxSource = Literal["daraja_c2b", "daraja_billing", "daraja_status", "sms", "manual"]


@dataclass(frozen=True, slots=True)
class Payment:
    id: UUID
    tenant_id: UUID | None
    trans_id: str
    source: str
    amount_cents: int
    trans_time: datetime
    operating_day: date
    shortcode: str | None
    account_ref: str | None
    payer_masked: str | None
    vehicle_id: UUID | None
    plate: str | None
    trip_id: UUID | None
    state: str
    reason: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CashHandin:
    id: UUID
    tenant_id: UUID
    vehicle_id: UUID
    plate: str
    operating_day: date
    amount_cents: int
    note: str | None
    by_user: UUID | None
    updated_at: datetime
    version: int


@dataclass(frozen=True, slots=True)
class Hesabu:
    vehicle_id: UUID
    plate: str
    trips: int
    expected_cents: int
    mpesa_cents: int
    cash_cents: int
    variance_cents: int


@dataclass(frozen=True, slots=True)
class InboxRun:
    pending: int
    duplicates: int
    rejected: int
    matched: int
    unmatched: int


@dataclass(frozen=True, slots=True)
class Invariant:
    name: str
    ok: bool
    detail: dict[str, Any]
