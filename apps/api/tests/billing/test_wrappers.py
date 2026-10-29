"""Billing wrappers against the published SQL surface, offline: every call is checked by `tests.contract`. Each part
waits for its batch: db's 0034 core, then adapters' money in."""

import json
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest

from rada.adapters.payments import StatementLine
from rada.billing.admin import BillingAdmin
from rada.billing.approvals import Approvals
from rada.billing.jobs import BillingJobs
from rada.billing.models import (
    Account,
    Allocation,
    Approval,
    ApprovalRule,
    CreditNote,
    Invoice,
    InvoiceLine,
    IssueRun,
    Movement,
    MpesaDay,
    Package,
    PreviewLine,
    PreviewPage,
    PullRange,
    Receipt,
    ReceiptsRun,
    Reconciliation,
    RemindersRun,
    SetAside,
    Settings,
    StatementDay,
    StatementStored,
    SubscriptionChange,
    TenantPrice,
    VerifyRun,
)
from rada.billing.money_in import MoneyIn
from rada.billing.store import BillingStore
from tests.contract import RecordingDb, assert_matches_returns, assert_matches_type, grants, signatures

CORE = pytest.mark.skipif("billing.packages_list" not in signatures(), reason="migration 0034 not landed")
MONEY_IN = pytest.mark.skipif("billing.receipt_record" not in signatures(), reason="money in not landed")

ACTOR, TENANT, INVOICE, APPROVAL, RECEIPT = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
DAY = date(2026, 11, 1)
AT = datetime(2026, 11, 1, 6, tzinfo=UTC)
LINE = StatementLine("TJN4X7Y2ZA", 150000, AT, "1234567", "pay bill online")


def published(role: str) -> set[str]:
    return {fn for (fn, _), roles in grants().items() if fn.startswith("billing.") and role in roles}


async def exercise_core(db: RecordingDb) -> None:
    s = BillingStore(db)
    await s.features_for(ACTOR, TENANT)
    await s.packages_list(ACTOR)
    await s.account_get(ACTOR, TENANT)
    await s.invoices_list(ACTOR, TENANT)
    await s.invoices_list(ACTOR, TENANT, DAY, 12)
    await s.invoice_get(ACTOR, TENANT, INVOICE)
    await s.invoice_lines(ACTOR, TENANT, INVOICE)
    await s.invoice_allocations(ACTOR, TENANT, INVOICE)
    await s.invoice_credit_notes(ACTOR, TENANT, INVOICE)
    await s.subscription_change(ACTOR, TENANT, "premium", 3)
    a = BillingAdmin(db)
    await a.settings_get(ACTOR)
    await a.settings_set(
        ACTOR,
        trial_days=30,
        reminder_days=[3, 7],
        pause_after_days=14,
        reminder_at=time(9, 0),
        mark_days=30,
        flag_bound_cents=250000,
        new_lookback_days=60,
        version=2,
    )
    await a.billing_from_set(ACTOR, AT, "go-live agreed", 2)
    await a.verify_mpesa_set(ACTOR, True, "Pull approved", 3)
    await a.package_upsert(ACTOR, "fleet", "Fleet", 40, 15, True)
    await a.package_upsert(ACTOR, "fleet", "Fleet", 40, 15, False, 4)
    await a.package_terms_set(ACTOR, "fleet", 150000, 30, 7)
    await a.package_terms_set(ACTOR, "fleet", 150000, 90, 14, AT)
    await a.package_feature_set(ACTOR, "fleet", "reports_csv", True)
    await a.tenant_price_set(ACTOR, TENANT, "standard", 90000, "launch discount")
    await a.tenant_price_set(ACTOR, TENANT, "standard", None, "discount ends", AT)
    await a.tenant_prices_list(ACTOR, TENANT)
    await a.invoice_extend(ACTOR, INVOICE, DAY + timedelta(days=7), "owner asked", 1)
    await a.credit_note_create(ACTOR, INVOICE, 5000, "tracker offline 3 days")
    await a.set_aside_list(ACTOR)
    await a.set_aside_list(ACTOR, "account_remind", str(TENANT), 20)
    await a.set_aside_list(ACTOR, "account_verify", str(TENANT), 20)
    await a.set_aside_clear(ACTOR, "payment", str(RECEIPT))
    await a.preview_next(ACTOR, DAY, DAY + timedelta(days=7))
    await a.preview_next(ACTOR, DAY, DAY + timedelta(days=7), DAY, TENANT, 100)
    p = Approvals(db)
    await p.approvals_list(ACTOR)
    await p.approvals_list(ACTOR, "stale", AT, APPROVAL, 100)
    await p.approval_decide(ACTOR, APPROVAL, True, None, 1)
    await p.approval_withdraw(ACTOR, APPROVAL, "raised in error", 1)
    await p.approval_rules_list(ACTOR)
    await p.approval_rule_set(ACTOR, "refund", 1, 250000, timedelta(days=1), "second approver above KSh 2,500", 4)


async def exercise_money_in(db: RecordingDb) -> None:
    m = MoneyIn(db)
    await m.receipt_record(ACTOR, TENANT, "cash", "SLIP-0042", 150000, DAY, None)
    await m.collection_record(ACTOR, "5123456", "TJN4X7Y2ZA", 150000, AT, "1234567", "on the statement, no callback")
    await m.receipt_assign(ACTOR, RECEIPT, TENANT, 2)
    await m.receipt_reassign(ACTOR, RECEIPT, TENANT, "paid for the sister company", 3)
    await m.refund_record(ACTOR, RECEIPT, 5000, "RFD12345")
    await m.mpesa_receipts_for_day(ACTOR, DAY)
    await m.mpesa_receipts_for_day(ACTOR, DAY, "TJN4X7Y2ZA", 100)
    assert (await m.receipt_verify(ACTOR, RECEIPT, "bank slip seen, no statement line", 4)).pending
    await m.statement_lines_for_day(ACTOR, DAY)
    await m.statement_lines_for_day(ACTOR, DAY, "TJN4X7Y2ZA", 100)
    await m.reconciliation_record(ACTOR, DAY, 12, 1800000, None)
    await m.receipts_held_list(ACTOR)
    await m.receipts_held_list(ACTOR, AT, RECEIPT, 100)


@CORE
async def test_every_core_api_call_is_on_the_contract():
    await exercise_core(RecordingDb("rada_api"))


@MONEY_IN
async def test_every_money_in_api_call_is_on_the_contract():
    await exercise_money_in(RecordingDb("rada_api"))


@CORE
@MONEY_IN
async def test_every_api_billing_procedure_is_wrapped():
    db = RecordingDb("rada_api")
    await exercise_core(db)
    await exercise_money_in(db)
    assert {fn for fn, _ in db.calls} == published("rada_api")


@CORE
async def test_every_worker_billing_procedure_is_wrapped():
    db = RecordingDb("rada_worker")
    jobs = BillingJobs(db)
    assert isinstance(await jobs.issue_invoices(), IssueRun)
    await jobs.issue_invoices(20, AT)
    assert isinstance(await jobs.apply_receipts(), ReceiptsRun)
    assert isinstance(await jobs.invoice_reminders(), RemindersRun)
    await jobs.invoice_reminders(20, AT)
    await jobs.invariants()
    await jobs.pull_window()
    await jobs.pull_window(AT)
    await jobs.statement_record("5123456", [LINE])
    await jobs.statement_pulled("5123456", AT)
    assert isinstance(await jobs.verify_receipts(), VerifyRun)
    await jobs.verify_receipts(20, AT)
    assert {fn for fn, _ in db.calls} == published("rada_worker")


@CORE
async def test_a_movement_says_whether_it_waits():
    waits = {"billing.credit_note_create": [{"id": None, "approval_id": APPROVAL}]}
    movement = await BillingAdmin(RecordingDb("rada_api", waits)).credit_note_create(ACTOR, INVOICE, 900000, "x")
    assert movement == Movement(None, APPROVAL) and movement.pending


@CORE
async def test_settings_are_sent_whole():
    with pytest.raises(TypeError):
        await BillingAdmin(RecordingDb("rada_api")).settings_set(ACTOR, trial_days=30, version=2)  # type: ignore[call-arg]


@CORE
def test_core_models_match_the_published_shapes():
    assert_matches_type(Package, "billing.package_t")
    assert_matches_type(Account, "billing.account_t")
    assert_matches_type(Invoice, "billing.invoice_t")
    assert_matches_type(InvoiceLine, "billing.invoice_line_t")
    assert_matches_type(Allocation, "billing.allocation_t")
    assert_matches_type(CreditNote, "billing.credit_note_t")
    assert_matches_type(Approval, "billing.approval_t")
    assert_matches_type(ApprovalRule, "billing.approval_rule_t")
    assert_matches_type(Settings, "billing.settings_t")
    assert_matches_type(TenantPrice, "billing.tenant_price_t")
    assert_matches_type(SetAside, "billing.set_aside_t")
    assert_matches_type(PreviewLine, "billing.preview_line_t")
    assert_matches_returns(SubscriptionChange, "billing.subscription_change")
    assert_matches_returns(Movement, "billing.credit_note_create")
    assert_matches_returns(IssueRun, "billing.job_issue_invoices")
    assert_matches_returns(RemindersRun, "billing.job_invoice_reminders")


@MONEY_IN
def test_money_in_models_match_the_published_shapes():
    assert_matches_type(Receipt, "billing.receipt_t")
    assert_matches_type(MpesaDay, "billing.mpesa_day_t")
    assert_matches_returns(StatementDay, "billing.statement_lines_for_day")
    assert_matches_returns(PullRange, "billing.pull_window")
    assert_matches_returns(StatementStored, "billing.statement_record")
    assert_matches_returns(VerifyRun, "billing.job_verify_receipts")
    assert_matches_type(Reconciliation, "billing.reconciliation_t")
    assert_matches_returns(ReceiptsRun, "billing.job_apply_receipts")
    assert_matches_returns(Movement, "billing.receipt_record")


@CORE
async def test_a_statement_page_goes_as_the_lines_the_procedure_reads():
    db = RecordingDb("rada_worker")
    await BillingJobs(db).statement_record("5123456", [LINE])
    (_, (shortcode, page)) = db.calls[-1]
    assert shortcode == "5123456"
    assert json.loads(page) == [
        {
            "trans_id": "TJN4X7Y2ZA",
            "amount_cents": 150000,
            "trx_at": "2026-11-01T06:00:00+00:00",
            "bill_ref": "1234567",
            "kind": "pay bill online",
        }
    ]


def preview_line(tenant: UUID, boundary: date) -> PreviewLine:
    return PreviewLine(tenant, boundary, uuid4(), "KDA 123A", "period", "standard", boundary, boundary, 150000)


def test_a_preview_page_counts_accounts_not_lines():
    one, two = uuid4(), uuid4()
    lines = [preview_line(one, DAY), preview_line(one, DAY), preview_line(two, DAY), preview_line(two, DAY)]
    assert PreviewPage.of(lines, 2).after == (DAY, two)
    assert PreviewPage.of(lines, 3).after is None
    assert PreviewPage.of([], 50) == PreviewPage((), None)


def test_a_movement_that_applied_does_not_wait():
    assert not Movement(uuid4(), None).pending
