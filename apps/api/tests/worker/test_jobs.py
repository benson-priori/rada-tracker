import asyncio
import json
import random
import re
from datetime import time, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from rada.adapters.clock import FakeClock
from rada.alerts.models import Sweep
from rada.billing.models import IssueRun, ReceiptsRun, RemindersRun
from rada.core.settings import Settings
from rada.worker.jobs import (
    BILLING_CHECKS,
    BILLING_PAGE,
    ENGINE_BEHIND_PAGE,
    IDLE_PAGE,
    LEARNING_LOOP,
    LEARNING_OUTCOMES,
    PRUNE_PAGE,
    RERUN_LOOP,
    RERUN_OUTCOMES,
    SILENT_PAGE,
    STAMP_PAGE,
    STAMP_REPEATS,
    export_backlog,
    issue_full,
    receipts_full,
    reminders_full,
    sweep_full,
)
from rada.worker.scheduler import JOB_TIMEOUT_S, JobRunner
from rada.worker.timing import Daily, Every
from tests.contract import RecordingDb
from tests.worker.support import AT, metrics, records, sample, table

ADR = Path(__file__).parents[4] / "docs" / "adr" / "0034-worker-process.md"


async def test_every_job_calls_its_procedure_as_the_worker_with_the_configured_windows():
    db = RecordingDb(
        "rada_worker",
        {
            "trips.rerun_work_list": [],
            "fleet.route_learning_tenants": [],
            "alerts.push_receipts_due": [],
            "trips.rules_preview_tenants": [],
        },
    )
    jobs, _ = table(db)
    seen = {}
    for name, job in jobs.items():
        before = len(db.calls)
        await job.run(asyncio.Event())
        seen[name] = db.calls[before:]
    first = {name: calls[0] for name, calls in seen.items()}
    assert first == {
        "payments.job_process_inbox": ("payments.job_process_inbox", (200,)),
        "payments.inbox_sweep": ("payments.inbox_stuck_list", (100,)),
        "payments.job_invariants": ("payments.job_invariants", (None,)),
        "alerts.job_trip_payment_alerts": (
            "alerts.job_trip_payment_alerts",
            (timedelta(minutes=30), timedelta(hours=12), 0.5),
        ),
        "alerts.job_tracker_silent": ("alerts.rules_current", ()),
        "alerts.job_idle_at_terminus": ("alerts.job_idle_at_terminus", (200,)),
        "alerts.job_notifications_sweep": ("alerts.job_notifications_sweep", ()),
        "alerts.job_release_stale_sms_reservations": (
            "alerts.job_release_stale_sms_reservations",
            (timedelta(minutes=15),),
        ),
        "alerts.push_receipts": ("alerts.push_receipts_due", (300,)),
        "trips.job_close_stale_trips": ("trips.job_close_stale_trips", (timedelta(hours=6),)),
        "trips.job_engine_behind": ("trips.job_engine_behind", (timedelta(minutes=30), 100)),
        "trips.rerun_late_records": ("trips.rerun_work_list", (50, timedelta(minutes=2))),
        "core.outbox_backlog": ("core.events_backlog", ()),
        "billing.job_issue_invoices": ("billing.job_issue_invoices", (50,)),
        "billing.job_apply_receipts": ("billing.job_apply_receipts", (50,)),
        "billing.job_invoice_reminders": ("billing.job_invoice_reminders", (50,)),
        "billing.job_invariants": ("billing.job_invariants", ()),
        "billing.verify_pull": ("billing.pull_window", ()),
        "telemetry.job_ensure_partitions": ("telemetry.job_ensure_partitions", (3,)),
        "trips.learn_routes": ("fleet.route_learning_tenants", (None, 1)),
        "trips.job_refresh_expected_takings": ("trips.job_refresh_expected_takings", (28, 5, 1_000)),
        "alerts.job_prune": ("alerts.job_prune", (timedelta(days=90), 10_000)),
        "core.job_prune_events": ("core.job_prune_events", (timedelta(days=7), 10_000)),
        "telemetry.job_apply_retention": ("telemetry.job_apply_retention", (13, 3)),
        "devices.job_prune_rejected": ("devices.job_prune_rejected", (AT - timedelta(days=30), 10_000)),
        "fleet.job_prune_place_cache": ("fleet.job_prune_place_cache", (10_000,)),
        "telemetry.job_prune_device_events": ("telemetry.job_prune_device_events", (13, 10_000)),
        "fleet.job_prune_learned_visits": ("fleet.job_prune_learned_visits", (timedelta(days=180), 10_000)),
        "identity.job_prune_rate_limits": ("identity.job_prune_rate_limits", (timedelta(days=1), 10_000)),
        "identity.job_prune_login_events": ("identity.job_prune_login_events", (timedelta(days=90), 10_000)),
        "trips.build_rules_preview": ("trips.rules_preview_tenants", (AT.replace(hour=0, minute=0), 2)),
    }
    assert [fn for fn, _ in seen["alerts.job_tracker_silent"]] == ["alerts.rules_current", "alerts.job_tracker_silent"]
    assert [fn for fn, _ in seen["telemetry.job_ensure_partitions"]] == [
        "telemetry.job_ensure_partitions",
        "telemetry.partition_status",
    ]


async def test_the_windows_come_from_settings():
    s = Settings(
        worker_inbox_batch=500,
        worker_payment_alert_grace_seconds=600,
        worker_payment_alert_lookback_seconds=7200,
        worker_payment_alert_low_ratio=0.3,
        worker_alerts_keep_days=30,
        worker_events_keep_days=3,
        worker_positions_keep_months=24,
        worker_raw_positions_keep_months=6,
        worker_learned_visits_keep_days=45,
        worker_login_events_keep_days=400,
        worker_rerun_batch=20,
        worker_rerun_settle_seconds=600,
        worker_rerun_day_budget_seconds=30,
        worker_engine_behind_minutes=45,
    )
    rules = {
        "version": 4,
        "tracker_silent_minutes": 90,
        "tracker_parked_minutes": 240,
        "tracker_power_lost_volts": 6,
        "idle_factor_pct": 200,
        "idle_min_minutes": 30,
        "idle_min_samples": 10,
        "idle_lookback_days": 28,
        "idle_day_start": time(5),
        "idle_day_end": time(20),
        "updated_at": AT,
        "updated_by": None,
    }
    db = RecordingDb("rada_worker", {"trips.rerun_work_list": [], "alerts.rules_current": rules})
    jobs, _ = table(db, s)
    for name in (
        "payments.job_process_inbox",
        "alerts.job_trip_payment_alerts",
        "alerts.job_tracker_silent",
        "alerts.job_idle_at_terminus",
        "trips.job_engine_behind",
        "alerts.job_prune",
        "core.job_prune_events",
        "telemetry.job_apply_retention",
        "telemetry.job_prune_device_events",
        "fleet.job_prune_learned_visits",
        "identity.job_prune_login_events",
        "trips.rerun_late_records",
    ):
        await jobs[name].run(asyncio.Event())
    assert [args for _, args in db.calls] == [
        (500,),
        (timedelta(minutes=10), timedelta(hours=2), 0.3),
        (),
        (timedelta(minutes=90), 500, timedelta(hours=4)),
        (200,),
        (timedelta(minutes=45), 100),
        (timedelta(days=30), 10_000),
        (timedelta(days=3), 10_000),
        (24, 6),
        (24, 10_000),
        (timedelta(days=45), 10_000),
        (timedelta(days=400), 10_000),
        (20, timedelta(minutes=10)),
    ]
    assert jobs["trips.rerun_late_records"].timeout == JOB_TIMEOUT_S + 20 * 30


class Hangs(RecordingDb):
    """A `RecordingDb` that never answers the procedures in `hung`."""

    def __init__(self, hung: set[str], script: dict):
        super().__init__("rada_worker", script)
        self.hung = hung

    async def call_one(self, fn, *args):
        if fn in self.hung:
            await asyncio.Event().wait()
        return await super().call_one(fn, *args)


async def test_a_rerun_day_and_a_tenant_over_their_budgets_count_as_timeouts_on_series_created_at_zero():
    script = {
        "trips.rerun_work_list": [{"vehicle_id": uuid4(), "day": AT.date(), "tenant_id": uuid4()}],
        "fleet.route_learning_tenants": [{"tenant_id": uuid4(), "zone_set_version": 3}],
    }
    db = Hangs({"trips.rerun_window", "fleet.zone_set_for_engine"}, script)
    s = Settings(worker_rerun_day_budget_seconds=0.01, worker_route_learning_budget_seconds=0.01)
    jobs, ops = table(db, s)
    loops = ((RERUN_LOOP, RERUN_OUTCOMES), (LEARNING_LOOP, LEARNING_OUTCOMES))

    def counted() -> dict:
        return {
            (loop, o): sample(ops, "rada_worker_items_total", loop=loop, outcome=o)
            for loop, outcomes in loops
            for o in outcomes
        }

    assert set(counted().values()) == {0}
    async with asyncio.timeout(5):
        await jobs["trips.rerun_late_records"].run(asyncio.Event())
        await jobs["trips.learn_routes"].run(asyncio.Event())
    assert {k: n for k, n in counted().items() if n} == {(RERUN_LOOP, "timeout"): 1, (LEARNING_LOOP, "timeout"): 1}
    assert db.args_of("trips.rerun_attempt_failed")


def test_daily_jobs_run_in_the_small_hours_one_at_a_time_and_frequent_ones_on_their_settings():
    jobs, _ = table(RecordingDb("rada_worker"), Settings(worker_inbox_interval_seconds=30))
    daily = sorted((j.schedule.hour, j.schedule.minute) for j in jobs.values() if isinstance(j.schedule, Daily))
    assert daily == [(0, m) for m in range(10, 60, 10)] + [(1, m) for m in range(0, 60, 10)] + [(2, 0), (2, 10)]
    assert jobs["payments.job_process_inbox"].schedule == Every(30)
    assert jobs["payments.job_process_inbox"].jitter == 3
    assert jobs["trips.job_close_stale_trips"].jitter == 30


def test_the_billing_jobs_run_on_the_spec_cadence_at_the_l7_page_and_on_their_settings():
    jobs, _ = table(RecordingDb("rada_worker"))
    assert {n: j.schedule for n, j in jobs.items() if n.startswith("billing.")} == {
        "billing.job_issue_invoices": Every(900),
        "billing.job_apply_receipts": Every(60),
        "billing.job_invoice_reminders": Every(1800),
        "billing.job_invariants": Every(900),
        "billing.verify_pull": Every(300),
    }
    assert BILLING_PAGE == 50
    s = Settings(
        worker_billing_issue_interval_seconds=300,
        worker_billing_receipts_interval_seconds=30,
        worker_billing_reminders_interval_seconds=600,
        worker_billing_invariants_interval_seconds=120,
        worker_billing_pull_interval_seconds=240,
    )
    jobs, _ = table(RecordingDb("rada_worker"), s)
    assert [jobs[n].schedule for n in sorted(jobs) if n.startswith("billing.")] == [
        Every(30),
        Every(120),
        Every(600),
        Every(300),
        Every(240),
    ]


@pytest.mark.parametrize(
    ("run", "full"),
    [
        (IssueRun(opened=20, decided=25, issued=0, set_aside=5), True),
        (IssueRun(opened=0, decided=50, issued=50, set_aside=0), True),
        (IssueRun(opened=0, decided=49, issued=49, set_aside=0), False),
        (IssueRun(opened=50, decided=0, issued=0, set_aside=0), True),
    ],
)
def test_the_issue_job_repeats_while_openings_decisions_and_set_asides_filled_the_page(run, full):
    assert issue_full(run) is full


def test_the_receipt_job_repeats_while_receipts_unwinds_and_set_asides_filled_the_page():
    assert receipts_full(ReceiptsRun(receipted=30, unwound=10, set_aside=10))
    assert not receipts_full(ReceiptsRun(receipted=49, unwound=0, set_aside=0))


def test_the_reminder_job_repeats_while_it_took_a_full_page_whatever_each_account_needed():
    assert reminders_full(RemindersRun(taken=50, reminded=3, paused=1, set_aside=0))
    assert not reminders_full(RemindersRun(taken=49, reminded=49, paused=0, set_aside=0))


@pytest.mark.parametrize(
    ("name", "full", "short"),
    [
        (
            "billing.job_issue_invoices",
            {"opened": 0, "decided": 50, "issued": 50, "set_aside": 0},
            {"opened": 0, "decided": 3, "issued": 3, "set_aside": 0},
        ),
        (
            "billing.job_apply_receipts",
            {"receipted": 50, "unwound": 0, "set_aside": 0},
            {"receipted": 7, "unwound": 0, "set_aside": 0},
        ),
        (
            "billing.job_invoice_reminders",
            {"taken": 50, "reminded": 50, "paused": 0, "set_aside": 0},
            {"taken": 2, "reminded": 2, "paused": 0, "set_aside": 0},
        ),
    ],
)
async def test_a_billing_job_is_called_again_at_once_after_a_full_page_and_stops_on_a_short_one(name, full, short):
    assert await repeats(name, [full, full, short]) == [name] * 3


def billing_rows(failing: dict[str, int] | None = None, extra: tuple[str, ...] = (), drop: str | None = None):
    failing = failing or {}
    names = [n for n in BILLING_CHECKS if n != drop] + list(extra)
    return [{"check_name": n, "failing": failing.get(n, 0)} for n in names]


async def test_each_billing_check_is_a_gauge_of_its_failing_rows_and_the_failing_ones_are_one_warning(caplog):
    db = RecordingDb("rada_worker", {"billing.job_invariants": billing_rows({"paid_mismatch": 2, "set_aside": 1})})
    jobs, ops = table(db)
    assert await jobs["billing.job_invariants"].run(asyncio.Event()) == {"checked": 36, "failing": 2}
    assert len(BILLING_CHECKS) == len(set(BILLING_CHECKS)) == 36
    assert sample(ops, "rada_billing_invariant_failing", check="paid_mismatch") == 2
    assert sample(ops, "rada_billing_invariant_failing", check="set_aside") == 1
    assert sample(ops, "rada_billing_invariant_failing", check="statement_conflict") == 0
    (line,) = records(caplog, "billing.checks_failing")
    assert (line.levelname, line.checks) == ("WARNING", {"paid_mismatch": 2, "set_aside": 1})


async def test_a_billing_check_outside_the_names_is_logged_and_not_exported_so_the_label_stays_bounded(caplog):
    db = RecordingDb("rada_worker", {"billing.job_invariants": billing_rows({"made_up": 4}, extra=("made_up",))})
    jobs, ops = table(db)
    assert await jobs["billing.job_invariants"].run(asyncio.Event()) == {"checked": 36, "failing": 0}
    assert sample(ops, "rada_billing_invariant_failing", check="made_up") is None
    (line,) = records(caplog, "billing.check_unknown")
    assert (line.levelname, line.checks) == ("ERROR", ["made_up"])


async def test_a_billing_check_no_longer_returned_is_logged_and_its_stale_value_removed(caplog):
    db = RecordingDb("rada_worker", {"billing.job_invariants": billing_rows({"receipt_held_1d": 3})})
    jobs, ops = table(db)
    await jobs["billing.job_invariants"].run(asyncio.Event())
    assert sample(ops, "rada_billing_invariant_failing", check="receipt_held_1d") == 3
    db.script["billing.job_invariants"] = billing_rows(drop="receipt_held_1d")
    assert await jobs["billing.job_invariants"].run(asyncio.Event()) == {"checked": 35, "failing": 0}
    assert sample(ops, "rada_billing_invariant_failing", check="receipt_held_1d") is None
    (line,) = records(caplog, "billing.check_missing")
    assert (line.levelname, line.checks) == ("ERROR", ["receipt_held_1d"])


def test_every_job_is_in_the_adr_table_and_the_table_names_no_job_that_does_not_exist():
    text = ADR.read_text(encoding="utf-8")
    listed = set(re.findall(r"^\| `([a-z]+\.[a-z_]+)` \|", text, flags=re.M))
    jobs, _ = table(RecordingDb("rada_worker"))
    assert listed == set(jobs)


def test_the_notification_sweep_repeats_only_while_a_case_was_full():
    assert sweep_full(Sweep(requeued=5000, unknown=0, expired=0))
    assert sweep_full(Sweep(requeued=0, unknown=0, expired=5000))
    assert not sweep_full(Sweep(requeued=4999, unknown=12, expired=0))


async def test_the_backlog_job_replaces_the_series_so_a_retired_consumer_disappears():
    rows = [
        {
            "consumer": "worker.billing",
            "last_id": 9,
            "backlog": 4,
            "oldest_pending": AT - timedelta(seconds=90),
            "parked": 1,
        },
        {"consumer": "worker.places", "last_id": 3, "backlog": 0, "oldest_pending": None, "parked": 0},
    ]
    db = RecordingDb("rada_worker", {"core.events_backlog": rows})
    ops, wm = metrics()
    out = await export_backlog(db, wm, FakeClock(AT))
    assert out == {"consumers": 2, "backlog": 4, "parked": 1}
    assert sample(ops, "rada_outbox_backlog_events", consumer="worker.billing") == 4
    assert sample(ops, "rada_outbox_oldest_pending_seconds", consumer="worker.billing") == 90
    assert sample(ops, "rada_outbox_oldest_pending_seconds", consumer="worker.places") == 0
    assert sample(ops, "rada_outbox_parked_events", consumer="worker.billing") == 1
    db.script["core.events_backlog"] = rows[1:]
    await export_backlog(db, wm, FakeClock(AT))
    assert sample(ops, "rada_outbox_backlog_events", consumer="worker.billing") is None
    assert sample(ops, "rada_outbox_parked_events", consumer="worker.billing") is None


async def test_a_failing_invariant_sets_its_gauge_and_is_logged_by_name_without_its_detail(caplog):
    rows = [
        {"name": "inbox_stuck", "ok": False, "detail": json.dumps({"trans_id": "SFA1234XYZ"})},
        {"name": "distinct_trans_ids", "ok": True, "detail": "{}"},
    ]
    db = RecordingDb("rada_worker", {"payments.job_invariants": rows})
    jobs, ops = table(db)
    assert await jobs["payments.job_invariants"].run(asyncio.Event()) == {"checked": 2, "failing": 1}
    assert sample(ops, "rada_payments_invariant_ok", name="inbox_stuck") == 0
    assert sample(ops, "rada_payments_invariant_ok", name="distinct_trans_ids") == 1
    (line,) = records(caplog, "payments.invariant_failed")
    assert (line.levelname, line.invariant) == ("ERROR", "inbox_stuck")
    assert "SFA1234XYZ" not in json.dumps(vars(line), default=str)


async def test_partition_status_is_exported_after_each_ensure():
    rows = [{"relation": "telemetry.positions", "partitions": 16, "months_ahead": 3, "default_rows": 2}]
    db = RecordingDb("rada_worker", {"telemetry.job_ensure_partitions": 1, "telemetry.partition_status": rows})
    jobs, ops = table(db)
    assert await jobs["telemetry.job_ensure_partitions"].run(asyncio.Event()) == {"created": 1, "relations": 1}
    assert sample(ops, "rada_telemetry_partition_months_ahead", relation="telemetry.positions") == 3
    assert sample(ops, "rada_telemetry_default_partition_rows", relation="telemetry.positions") == 2


async def test_the_inbox_sweep_repeats_while_its_page_was_full():
    jobs, _ = table(RecordingDb("rada_worker"))
    job = jobs["payments.inbox_sweep"]
    run = await job.run(asyncio.Event())
    assert job.repeat_while is not None
    assert job.repeat_while(run) is run.more


async def repeats(name: str, results: list) -> list[str]:
    pages = iter(results)
    db = RecordingDb("rada_worker", {name: lambda *_: next(pages)})
    jobs, _ = table(db)
    _, wm = metrics()
    assert await JobRunner(jobs[name], FakeClock(AT), wm, random.Random(0)).run_once(asyncio.Event()) is None
    return [fn for fn, _ in db.calls]


@pytest.mark.parametrize(
    "name",
    [
        "core.job_prune_events",
        "fleet.job_prune_place_cache",
        "telemetry.job_prune_device_events",
        "devices.job_prune_rejected",
        "fleet.job_prune_learned_visits",
        "identity.job_prune_login_events",
    ],
)
async def test_a_prune_repeats_while_a_call_deleted_a_full_page_and_stops_on_a_short_one(name):
    assert await repeats(name, [PRUNE_PAGE, PRUNE_PAGE, 7]) == [name] * 3


async def test_the_alerts_prune_repeats_while_any_kind_filled_its_page_and_stops_when_none_did():
    full = PRUNE_PAGE
    pages = [
        {"notifications": full, "reservations": 0, "reports": 3},
        {"notifications": 12, "reservations": full, "reports": 0},
        {"notifications": 0, "reservations": 4, "reports": full},
        {"notifications": full - 1, "reservations": full - 1, "reports": full - 1},
    ]
    assert await repeats("alerts.job_prune", pages) == ["alerts.job_prune"] * 4


async def test_the_silent_tracker_job_repeats_while_a_call_considered_a_full_page_and_stops_on_a_short_one():
    pages = [
        {"raised": SILENT_PAGE, "considered": SILENT_PAGE},
        {"raised": 2, "considered": SILENT_PAGE},
        {"raised": 7, "considered": 7},
    ]
    assert (
        await repeats("alerts.job_tracker_silent", pages) == ["alerts.rules_current", "alerts.job_tracker_silent"] * 3
    )


async def test_the_idle_job_repeats_while_a_call_considered_a_full_page_and_stops_on_a_short_one():
    pages = [
        {"raised": IDLE_PAGE, "considered": IDLE_PAGE, "resolved": 3},
        {"raised": 0, "considered": IDLE_PAGE, "resolved": 0},
        {"raised": 4, "considered": 4, "resolved": 0},
    ]
    assert await repeats("alerts.job_idle_at_terminus", pages) == ["alerts.job_idle_at_terminus"] * 3


async def test_the_engine_behind_job_repeats_while_a_call_raised_a_full_page_and_stops_on_a_short_one():
    pages = [
        {"raised": ENGINE_BEHIND_PAGE, "behind": 250, "cleared": 0},
        {"raised": ENGINE_BEHIND_PAGE, "behind": 250, "cleared": 0},
        {"raised": 50, "behind": 250, "cleared": 3},
    ]
    assert await repeats("trips.job_engine_behind", pages) == ["trips.job_engine_behind"] * 3


async def test_the_rate_limit_prune_repeats_while_hits_or_budgets_filled_the_page_and_stops_when_neither_did():
    full = PRUNE_PAGE
    pages = [{"hits": full, "budgets": 3}, {"hits": 0, "budgets": full}, {"hits": full - 1, "budgets": full - 1}]
    assert await repeats("identity.job_prune_rate_limits", pages) == ["identity.job_prune_rate_limits"] * 3


async def test_the_takings_refresh_repeats_while_it_stamped_a_full_page_whatever_the_cells():
    pages = [{"cells": 40, "stamped": STAMP_PAGE}, {"cells": STAMP_PAGE, "stamped": 9}]
    assert await repeats("trips.job_refresh_expected_takings", pages) == ["trips.job_refresh_expected_takings"] * 2


async def test_the_takings_refresh_stamps_in_short_pages_but_keeps_its_nightly_reach():
    db = RecordingDb("rada_worker", {"trips.job_refresh_expected_takings": {"cells": 40, "stamped": STAMP_PAGE}})
    jobs, _ = table(db)
    job = jobs["trips.job_refresh_expected_takings"]
    _, wm = metrics()
    await JobRunner(job, FakeClock(AT), wm, random.Random(0)).run_once(asyncio.Event())
    assert len(db.calls) == job.repeat_max == STAMP_REPEATS
    assert STAMP_PAGE * STAMP_REPEATS == 100_000


async def test_a_prune_that_stays_full_stops_at_the_repeat_cap():
    db = RecordingDb("rada_worker", {"fleet.job_prune_place_cache": PRUNE_PAGE})
    jobs, _ = table(db)
    job = jobs["fleet.job_prune_place_cache"]
    _, wm = metrics()
    await JobRunner(job, FakeClock(AT), wm, random.Random(0)).run_once(asyncio.Event())
    assert len(db.calls) == job.repeat_max
