"""Request and response shapes of a fleet's money routes. Responses are allowlists over the procedures' rows (the
tenant and the intake's internals stay out); requests forbid unknown fields, and the cash hand-in is a whole
replacement, so every field is required and nothing is reset by leaving it out."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from rada.api.security.models import ResponseModel, StrictModel
from rada.payments.models import CashHandin, Hesabu, Payment

PaymentState = Literal["pending", "matched", "unmatched", "assigned", "rejected", "reversed", "collection"]
"""As `payments.payments` checks it."""
Cents = Annotated[int, Field(strict=True, ge=0, le=10_000_000)]
Note = Annotated[str, Field(max_length=200)]
Reason = Annotated[str, Field(min_length=1, max_length=200)]
Version = Annotated[int, Field(strict=True, ge=1)]


class HesabuRowOut(ResponseModel):
    vehicle_id: UUID
    plate: str
    trips: int
    expected_cents: int
    mpesa_cents: int
    cash_cents: int
    variance_cents: int

    @classmethod
    def of(cls, h: Hesabu) -> "HesabuRowOut":
        return cls(
            vehicle_id=h.vehicle_id,
            plate=h.plate,
            trips=h.trips,
            expected_cents=h.expected_cents,
            mpesa_cents=h.mpesa_cents,
            cash_cents=h.cash_cents,
            variance_cents=h.variance_cents,
        )


class HesabuOut(ResponseModel):
    """`day` is the operating day read, the current one when the request named none. `total` counts every vehicle the
    search reaches that day, not just this page."""

    day: date
    items: list[HesabuRowOut]
    total: int


class PaymentOut(ResponseModel):
    id: UUID
    trans_id: str
    amount_cents: int
    trans_time: datetime
    operating_day: date
    shortcode: str | None
    account_ref: str | None
    payer_masked: str | None
    vehicle_id: UUID | None
    plate: str | None
    trip_id: UUID | None
    state: PaymentState
    reason: str | None

    @classmethod
    def of(cls, p: Payment) -> "PaymentOut":
        return cls(
            id=p.id,
            trans_id=p.trans_id,
            amount_cents=p.amount_cents,
            trans_time=p.trans_time,
            operating_day=p.operating_day,
            shortcode=p.shortcode,
            account_ref=p.account_ref,
            payer_masked=p.payer_masked,
            vehicle_id=p.vehicle_id,
            plate=p.plate,
            trip_id=p.trip_id,
            state=p.state,
            reason=p.reason,
        )


class PaymentsOut(ResponseModel):
    """Newest first by the payment's own time. `total` counts every payment the search reaches, not just this
    page."""

    items: list[PaymentOut]
    total: int


class AssignIn(StrictModel):
    """The trip the vehicle was on when the payment was made; the reason is audited."""

    trip_id: UUID
    reason: Reason


class CashHandinIn(StrictModel):
    """The day's whole hand-in. `version` is the one `GET` answered, or `null` when it answered none."""

    amount_cents: Cents
    note: Note | None
    version: Version | None


class CashHandinOut(ResponseModel):
    vehicle_id: UUID
    plate: str
    operating_day: date
    amount_cents: int
    note: str | None
    by_user: UUID | None
    updated_at: datetime
    version: int

    @classmethod
    def of(cls, c: CashHandin) -> "CashHandinOut":
        return cls(
            vehicle_id=c.vehicle_id,
            plate=c.plate,
            operating_day=c.operating_day,
            amount_cents=c.amount_cents,
            note=c.note,
            by_user=c.by_user,
            updated_at=c.updated_at,
            version=c.version,
        )
