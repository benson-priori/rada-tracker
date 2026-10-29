from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal, Self
from uuid import UUID

ApprovalState = Literal["pending", "applied", "rejected", "stale", "withdrawn"]
ReceiptMethod = Literal["mpesa", "cash", "bank"]
SetAsideKind = Literal["account_issue", "account_remind", "account_verify", "payment"]


@dataclass(frozen=True, slots=True)
class Package:
    """A package and its terms in force now. The terms fields are None while it has none; the `next_*` fields are
    the one scheduled change, if any."""

    code: str
    name: str
    rank: int
    sort_order: int
    active: bool
    price_cents: int | None
    period_days: int | None
    due_days: int | None
    terms_from: datetime | None
    next_price_cents: int | None
    next_period_days: int | None
    next_due_days: int | None
    next_from: datetime | None
    features: list[str]
    version: int


@dataclass(frozen=True, slots=True)
class Account:
    """A tenant's billing account. `price_cents` is the current billable period's frozen unit price;
    `next_price_cents` is what the next period would charge as things stand."""

    tenant_id: UUID
    account_no: str
    trial_ends_on: date | None
    period_id: UUID | None
    period_kind: str | None
    period_starts_on: date | None
    period_ends_on: date | None
    next_mark_on: date | None
    next_starts_on: date
    package_now: str
    package_next: str
    applies_on: date | None
    price_cents: int | None
    next_price_cents: int
    credit_cents: int
    restricted_since: datetime | None
    restricted_for: UUID | None
    version: int


@dataclass(frozen=True, slots=True)
class Invoice:
    id: UUID
    tenant_id: UUID
    period_id: UUID
    boundary_on: date
    number: str
    status: str
    issued_at: datetime
    due_on: date
    clock_on: date
    total_cents: int
    credited_cents: int
    paid_cents: int
    reminded_step: int
    version: int
    last_extended_at: datetime | None


@dataclass(frozen=True, slots=True)
class InvoiceLine:
    invoice_id: UUID
    vehicle_id: UUID
    plate: str
    period_id: UUID
    kind: str
    package_code: str
    from_on: date
    to_on: date
    amount_cents: int


@dataclass(frozen=True, slots=True)
class Allocation:
    id: int
    receipt_id: UUID
    invoice_id: UUID
    amount_cents: int
    reason: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CreditNote:
    """`created_by` is None on the system's `period_cut` note."""

    id: UUID
    invoice_id: UUID
    amount_cents: int
    reason: str
    created_by: UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SubscriptionChange:
    applies_on: date
    version: int


@dataclass(frozen=True, slots=True)
class Movement:
    """A staff movement's answer: `id` when it applied at once, `approval_id` when it waits for approval."""

    id: UUID | None
    approval_id: UUID | None

    @property
    def pending(self) -> bool:
        return self.approval_id is not None


@dataclass(frozen=True, slots=True)
class Approval:
    """`payload` holds the action's keys (spec 7.1); `tenant_id`, `amount_cents` and `ref_id` are None where the
    action has none."""

    id: UUID
    action: str
    tenant_id: UUID | None
    amount_cents: int | None
    subject: str
    ref_id: UUID | None
    payload: dict[str, Any]
    requested_by: UUID
    requested_at: datetime
    needed: int
    approvals: int
    state: ApprovalState
    stale_reason: str | None
    decided_at: datetime | None
    version: int


@dataclass(frozen=True, slots=True)
class ApprovalRule:
    """One registered action's rule. The `next_*` fields are the one lowering waiting to take effect, if any."""

    action: str
    label: str
    moves_money: bool
    permission: str
    approvals_needed: int
    above_cents: int
    delay: timedelta
    from_at: datetime
    set_by: UUID | None
    next_approvals_needed: int | None
    next_above_cents: int | None
    next_delay: timedelta | None
    next_from_at: datetime | None
    version: int


@dataclass(frozen=True, slots=True)
class Settings:
    """The one billing settings row. Its `version` is taken by `settings_set`, `billing_from_set` and
    `verify_mpesa_set` alike."""

    trial_days: int
    reminder_days: list[int]
    pause_after_days: int
    reminder_at: time
    mark_days: int
    flag_bound_cents: int
    new_lookback_days: int
    issue_settle: timedelta
    verify_mpesa: bool
    billing_from: datetime | None
    version: int


@dataclass(frozen=True, slots=True)
class TenantPrice:
    """A tenant's price override for a package. A None `price_cents` is a row that clears the override."""

    package_code: str
    price_cents: int | None
    reason: str
    from_at: datetime
    set_by: UUID
    set_at: datetime
    in_force: bool


@dataclass(frozen=True, slots=True)
class SetAside:
    kind: SetAsideKind
    ref: str
    sqlstate: str
    hint: str | None
    attempts: int
    first_at: datetime
    retry_at: datetime


@dataclass(frozen=True, slots=True)
class PreviewLine:
    tenant_id: UUID
    boundary_on: date
    vehicle_id: UUID
    plate: str
    kind: str
    package_code: str
    from_on: date
    to_on: date
    amount_cents: int


@dataclass(frozen=True, slots=True)
class PreviewPage:
    """Every line of up to `limit` accounts, by next boundary then tenant. `after` is the next page's cursor, the
    last account's (boundary_on, tenant_id), None on the last page."""

    lines: tuple[PreviewLine, ...]
    after: tuple[date, UUID] | None

    @classmethod
    def of(cls, lines: Sequence[PreviewLine], limit: int) -> Self:
        full = len({(x.boundary_on, x.tenant_id) for x in lines}) >= limit
        return cls(tuple(lines), (lines[-1].boundary_on, lines[-1].tenant_id) if full else None)


@dataclass(frozen=True, slots=True)
class Reconciliation:
    """A day's M-Pesa receipts against the statement's figures, which staff type in. Rada's side is computed."""

    day: date
    receipts: int
    amount_cents: int
    statement_receipts: int
    statement_amount_cents: int
    diff_receipts: int
    diff_cents: int


@dataclass(frozen=True, slots=True)
class Receipt:
    """Money received for invoices. `account_ref` and `payer_masked` come with control and bidi characters shown as
    `<U+XXXX>` marks: render them as text, never as HTML."""

    id: UUID
    tenant_id: UUID | None
    method: ReceiptMethod
    payment_id: UUID | None
    reference: str
    account_ref: str | None
    amount_cents: int
    allocated_cents: int
    refunded_cents: int
    paid_at: datetime
    received_at: datetime
    state: str
    hold_reason: str | None
    verified_by: str | None
    verified_at: datetime | None
    recorded_by: UUID | None
    note: str | None
    shortcode: str | None
    payer_masked: str | None
    version: int


@dataclass(frozen=True, slots=True)
class MpesaDay:
    """One M-Pesa payment into Rada's shortcodes on a Nairobi calendar day, for the daily reconciliation."""

    trans_id: str
    amount_cents: int
    trans_time: datetime
    shortcode: str
    receipt_id: UUID | None
    state: str | None
    hold_reason: str | None
    tenant_id: UUID | None
    account_ref: str | None
    payer_masked: str | None


@dataclass(frozen=True, slots=True)
class StatementDay:
    """One line of Rada's pulled paybill statement on a Nairobi calendar day, to set beside `MpesaDay`. `payment_id`
    is null while no collection payment of its TransID exists. `bill_ref` is payer-typed: render it as text."""

    trans_id: str
    shortcode: str
    amount_cents: int
    trx_at: datetime
    bill_ref: str
    kind: str
    pays: bool
    pulled_at: datetime
    conflict_at: datetime | None
    payment_id: UUID | None


@dataclass(frozen=True, slots=True)
class IssueRun:
    opened: int
    decided: int
    issued: int
    set_aside: int


@dataclass(frozen=True, slots=True)
class ReceiptsRun:
    receipted: int
    unwound: int
    set_aside: int


@dataclass(frozen=True, slots=True)
class RemindersRun:
    taken: int
    reminded: int
    paused: int
    set_aside: int


@dataclass(frozen=True, slots=True)
class PullRange:
    shortcode: str
    start_at: datetime
    end_at: datetime


@dataclass(frozen=True, slots=True)
class StatementStored:
    stored: int
    seen: int
    conflicting: int


@dataclass(frozen=True, slots=True)
class VerifyRun:
    verified: int
    failed: int
    set_aside: int


@dataclass(frozen=True, slots=True)
class InvariantCheck:
    check_name: str
    failing: int
