"""Alerts wrappers against the published SQL surface, offline: every call is checked by `tests.contract`."""

import json
import re
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import pytest

from rada.alerts.jobs import AlertsJobs
from rada.alerts.models import (
    NOTICE_EXPIRY,
    Alert,
    AlertFilter,
    AlertRules,
    AlertSwitch,
    BudgetStatus,
    Claimed,
    Enqueued,
    IdleRun,
    Notification,
    PaymentAlertRun,
    Pruned,
    Raised,
    Sweep,
    TrackerSilentRun,
)
from rada.alerts.notices import Notices
from rada.alerts.store import AlertsStore
from rada.core.errors import Conflict
from tests.contract import RecordingDb, assert_matches_returns, assert_matches_type, grants, signatures

ACTOR, TENANT, VEHICLE, ALERT, USER = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
AT = datetime(2026, 10, 24, 6, tzinfo=UTC)
METER = {
    "alerts.sms_budget_reserve",
    "alerts.sms_budget_reserve_notice",
    "alerts.sms_budget_reserve_security",
    "alerts.sms_budget_settle",
}
DELIVERY = {"alerts.delivery_report_record"}
CLAIMED = Claimed(7, TENANT, USER, "sms", "alert.no_payment", {}, 0, None, "ntf:7", "+254712345678", 9001)


def granted(role: str) -> set[str]:
    return {fn for (fn, _), roles in grants().items() if fn.startswith("alerts.") and role in roles}


async def test_every_api_call_is_on_the_contract_and_every_api_procedure_but_the_meters_is_wrapped():
    db = RecordingDb("rada_api")
    s = AlertsStore(db)
    await s.list_for_tenant(ACTOR, TENANT)
    await s.list_for_tenant(ACTOR, TENANT, AlertFilter(status="open", vehicle=VEHICLE, limit=20))
    await s.alert_get(ACTOR, TENANT, ALERT)
    await s.acknowledge(ACTOR, TENANT, ALERT)
    await s.resolve(ACTOR, TENANT, ALERT)
    await s.resolve(ACTOR, TENANT, ALERT, "driver paid in cash")
    await s.notifications_list(ACTOR, TENANT)
    await s.notifications_list(ACTOR, TENANT, AT, 50, 900)
    await s.quiet_hours_set(ACTOR, time(21, 0), time(6, 30))
    await s.tenant_cap_set(ACTOR, TENANT, 20)
    await s.tenant_cap_set(ACTOR, TENANT, None)
    await s.auto_zones_hold_set(ACTOR, 3)
    limits = {"budget_cents": 50000, "message_cap": 500, "tenant_daily_cap": 50, "notice_share_pct": 70}
    await s.sms_budget_set(ACTOR, **limits, otp_share_pct=80)
    await s.sms_budget_set(ACTOR, **limits, otp_share_pct=80, security_reserve_pct=5)
    assert db.args_of("alerts.sms_budget_set_v2")[-1] == 5
    await s.sms_budget_status()
    await s.preferences(ACTOR, TENANT)
    await s.preferences_set(ACTOR, TENANT, {"tracker_silent": False})
    assert json.loads(db.args_of("alerts.preferences_set")[2]) == {"tracker_silent": False}
    await s.rules(ACTOR)
    await s.rules_set(ACTOR, 3, {"tracker_silent_minutes": 30, "idle_day_start": time(5, 0)})
    assert db.args_of("alerts.rules_set")[1] == 3
    assert json.loads(db.args_of("alerts.rules_set")[2]) == {"tracker_silent_minutes": 30, "idle_day_start": "05:00:00"}
    assert {fn for fn, _ in db.calls} == granted("rada_api") - METER - DELIVERY


async def test_every_worker_call_is_on_the_contract_and_every_worker_procedure_but_the_meters_is_wrapped():
    kept = {"result": "recorded", "notification_id": 1, "token_disabled": False}
    db = RecordingDb("rada_worker", {"alerts.push_receipt_record": kept})
    n, j = Notices(db), AlertsJobs(db)
    await n.raise_alert(TENANT, "no_payment", "warning", "no_payment:trip:1", "No payment", "KDA 001A ran Kencom")
    await n.raise_alert(
        TENANT, "no_payment", "critical", "k2", "t", "b", vehicle=VEHICLE, payload={"n": 1}, expires_in=timedelta(1)
    )
    await n.notify_members(TENANT, VEHICLE, "alerts_manage", "install.owner_notified", {"plate": "KDA 001A"}, "k3")
    await n.notify_members(TENANT, None, "alerts_manage", "t", {}, "k4", severity="critical", alert=ALERT)
    await n.enqueue(TENANT, USER, "install.owner_notified", {"plate": "KDA 001A"}, "k5")
    await n.claim("worker-1", limit=50, lease_seconds=120)
    await n.begin_send(CLAIMED)
    await n.release(CLAIMED)
    await n.mark(CLAIMED, "sent")
    await n.mark(CLAIMED, "sent", provider="africastalking", provider_ref="ATXid_1")
    await n.mark(CLAIMED, "retry", "provider_temporary", 30)
    await j.notifications_sweep()
    await j.trip_payment_alerts(grace=timedelta(minutes=30), lookback=timedelta(hours=12), low_ratio=0.5)
    await j.tracker_silent(silent_for=timedelta(minutes=30), parked_for=timedelta(hours=3), limit=500)
    await j.rules()
    await j.idle_at_terminus(limit=200)
    await j.prune(keep=timedelta(days=90))
    await j.release_stale_sms_reservations(older_than=timedelta(minutes=15))
    await n.push_token_disable("ExponentPushToken[0000000000000000000000]", "device_not_registered")
    await j.push_receipts_due(limit=300)
    await j.push_receipt_record("0190a1b2-0000-7000-8000-000000000001", "delivered")
    called = {fn for fn, _ in db.calls}
    assert called - {"identity.push_token_disable"} == granted("rada_worker") - METER - {"alerts.sms_budget_status"}


async def test_a_send_is_marked_with_the_providers_id_or_with_neither_when_it_gave_none():
    db = RecordingDb("rada_worker")
    await Notices(db).mark(CLAIMED, "sent", provider="africastalking", provider_ref="ATXid_1")
    assert db.args_of("alerts.notification_mark")[-2:] == ("africastalking", "ATXid_1")
    await Notices(db).mark(CLAIMED, "sent", provider="africastalking", provider_ref=None)
    assert len(db.args_of("alerts.notification_mark")) == 5


def test_models_match_the_composite_types():
    assert_matches_type(Alert, "alerts.alert_t")
    assert_matches_type(Notification, "alerts.notification_t")
    assert_matches_returns(Claimed, "alerts.notification_claim_batch")
    assert_matches_returns(Raised, "alerts.raise_alert")
    assert_matches_returns(Enqueued, "alerts.notification_enqueue")
    assert_matches_returns(Sweep, "alerts.job_notifications_sweep")
    assert_matches_returns(PaymentAlertRun, "alerts.job_trip_payment_alerts")
    assert_matches_returns(TrackerSilentRun, "alerts.job_tracker_silent")
    assert_matches_returns(IdleRun, "alerts.job_idle_at_terminus")
    assert_matches_returns(AlertRules, "alerts.rules_current")
    assert_matches_returns(AlertRules, "alerts.rules_get")
    assert_matches_returns(AlertRules, "alerts.rules_set")
    assert_matches_returns(AlertSwitch, "alerts.preferences_get")
    assert_matches_returns(AlertSwitch, "alerts.preferences_set")
    assert_matches_returns(Pruned, "alerts.job_prune")
    assert_matches_returns(BudgetStatus, "alerts.sms_budget_status")


@pytest.mark.parametrize("fn", ["alerts.notify_members", "alerts.notification_enqueue"])
def test_the_notice_expiry_is_the_procedures_own_default(fn):
    (sig,) = signatures()[fn]
    (default,) = [p.default for p in sig.params if p.name == "p_expires_in"]
    hours = int(re.fullmatch(r"interval '(\d+) hours'", default).group(1))
    assert timedelta(hours=hours) == NOTICE_EXPIRY


async def test_a_lost_claim_means_skip_and_any_other_refusal_raises():
    def refuse(code):
        def call(*_):
            raise Conflict("refused", code=code)

        return call

    lost = RecordingDb("rada_worker", {"alerts.notification_begin_send": refuse("notification_state")})
    assert await Notices(lost).begin_send(CLAIMED) is False
    other = RecordingDb("rada_worker", {"alerts.notification_begin_send": refuse("something_else")})
    with pytest.raises(Conflict):
        await Notices(other).begin_send(CLAIMED)
    db = RecordingDb("rada_worker")
    assert await Notices(db).begin_send(CLAIMED) is True
    assert db.args_of("alerts.notification_begin_send") == (7, 9001)


def test_a_claimed_row_never_prints_the_recipients_phone():
    row = CLAIMED
    assert "+254712345678" not in repr(row) and "712345678" not in str(row) and "9001" not in repr(row)
    assert row.destination == "+254712345678"


async def test_raise_alert_leaves_the_expiry_to_the_procedure_unless_one_is_stated():
    db = RecordingDb("rada_worker")
    await Notices(db).raise_alert(TENANT, "no_payment", "warning", "k1", "t", "b")
    args = db.args_of("alerts.raise_alert")
    assert len(args) == 10 and args[8] == "{}" and args[9] is True


async def test_the_next_page_starts_strictly_before_the_last_alert():
    last = Alert(ALERT, TENANT, None, None, None, "no_payment", "warning", "t", "b", {}, "open", 1, AT, AT, *[None] * 5)
    page = AlertFilter(status="open", limit=20).after(last)
    db = RecordingDb("rada_api")
    await AlertsStore(db).list_for_tenant(ACTOR, TENANT, page)
    sent = json.loads(db.args_of("alerts.list_for_tenant")[2])
    assert sent == {"status": "open", "limit": 20, "before_at": AT.isoformat(), "before_id": str(ALERT)}
