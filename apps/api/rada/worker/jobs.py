"""Every scheduled job of the worker, its timing and its arguments: the one place to read when something runs.

Each job is idempotent (ADR-0034 section 2), which is what makes the early retry and an overlap with a second
worker safe. Daily times are UTC; Nairobi is UTC+3 all year.
"""

import asyncio
import functools
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Protocol

from rada.adapters.clock.port import Clock
from rada.adapters.geocoder.pg_store import PgPlaceStore
from rada.adapters.payments import StatementSource
from rada.adapters.push import PushGateway
from rada.alerts.jobs import AlertsJobs
from rada.alerts.models import IdleRun, Pruned, Sweep, TrackerSilentRun
from rada.alerts.receipts import PushReceiptsJob
from rada.billing.jobs import BillingJobs
from rada.billing.models import IssueRun, ReceiptsRun, RemindersRun
from rada.core.db import Db
from rada.core.maintenance import CoreJobs
from rada.core.outbox import backlog
from rada.core.settings import Settings
from rada.devices.jobs import DeviceJobs
from rada.fleet.jobs import FleetJobs
from rada.fleet.lookups import FleetLookups
from rada.identity.jobs import CountersPruned, IdentityJobs
from rada.payments.intake import InboxSweeper
from rada.payments.jobs import PaymentsJobs
from rada.trips.engine_store import EngineStore
from rada.trips.engines import EngineChoice
from rada.trips.learning_job import OUTCOMES as LEARNING_OUTCOMES, LearningRun, RouteLearningJob
from rada.trips.models import EngineBehind, Refreshed
from rada.trips.rerun import OUTCOMES as RERUN_OUTCOMES, PgRerun, RerunJob
from rada.trips.rules_preview import OUTCOMES as PREVIEW_OUTCOMES, PgRulesPreview, PreviewRun, RulesPreviewJob
from rada.worker.learning import LearningSources
from rada.worker.metrics import WorkerMetrics, replace
from rada.worker.pull import StatementPull
from rada.worker.scheduler import JOB_TIMEOUT_S, Job
from rada.worker.timing import Daily, Every

log = logging.getLogger("rada.worker.jobs")

DAILY_JITTER_S = 60.0
SWEEP_PAGE = 5000
"""`alerts.job_notifications_sweep` handles at most this many rows of each case per call."""
SILENT_PAGE = 500
"""The `tracker_silent` alerts `alerts.job_tracker_silent` raises at most per call. Each fans out to the tenant's alert
managers in the same transaction, so the page stays under the database's cap of 1000."""
IDLE_PAGE = 200
"""The `idle_at_terminus` alerts `alerts.job_idle_at_terminus` raises at most per call, under the same cap."""
ENGINE_BEHIND_PAGE = 100
"""The `trip_engine_behind` alerts `trips.job_engine_behind` raises at most per call; a full page runs it again, and
vehicles already alerted are skipped, so the repeats reach the whole fleet."""
PRUNE_PAGE = 10_000
"""The rows a daily batch job writes at most per call: the deletes of `core.job_prune_events`,
`alerts.job_prune` and `identity.job_prune_rate_limits` (of each kind), `telemetry.job_prune_device_events`,
`devices.job_prune_rejected`, `fleet.job_prune_place_cache`, `fleet.job_prune_learned_visits` and
`identity.job_prune_login_events`."""
RATE_LIMITS_KEEP = timedelta(days=1)
"""The keep of `identity.job_prune_rate_limits`: a rate-limit window is at most a day, so a shorter keep would
reopen live limits (OTP and invite sends), and the database refuses one."""
STAMP_PAGE = 1_000
"""The trips `trips.job_refresh_expected_takings` stamps at most per call. Each stamped closed trip also holds its
`trips.vehicle_days` row, and the call holds the placing pass's lock, until it commits, so the page stays small."""
STAMP_REPEATS = 100
"""Calls of `trips.job_refresh_expected_takings` in one nightly run: up to 100,000 trips stamped, in short holds."""
LEARNING_PAGE = 1
"""Tenants per call of `trips.learn_routes`. The call's timeout is the page's budgets plus its own two reads (the
listing and the thresholds), so a tenant's budget, which times that tenant out and moves the pass on, always ends
before the timeout, which would leave the pass on the same tenant every night."""
LEARNING_REPEATS = 500
"""Calls of `trips.learn_routes` in one nightly run at most. The job remembers the last tenant done, so a list longer
than one night carries on the next night."""
LEARNING_UNTIL = time(2, 0)
"""No tenant is started after 02:00 UTC (05:00 in Nairobi): the plan's CPU and the re-runs a publish queues share the
worker with the trip engine, so they keep to the night, and the rest of the list waits for the next one."""
RERUN_LOOP = "rerun"
"""The `loop` label of `rada_worker_items_total` under which `trips.rerun_late_records` counts each day it tries, by
`RERUN_OUTCOMES`. Ops alerts on `timeout`, a day over its budget."""
LEARNING_LOOP = "route_learning"
"""The same for each tenant `trips.learn_routes` learns, by `LEARNING_OUTCOMES`."""
PREVIEW_LOOP = "rules_preview"
"""The same for each fleet `trips.build_rules_preview` previews, by `PREVIEW_OUTCOMES`."""
PREVIEW_PAGE = 1
"""Fleets per call of `trips.build_rules_preview`. As with `LEARNING_PAGE`, the call's timeout is the page's budgets
plus its own reads, so a fleet's budget always ends first and the pass moves on."""
PREVIEW_BUDGET = timedelta(minutes=20)
"""How long one fleet's preview may take: a week of every vehicle's positions replayed once. One over it is passed
over until the next night."""
PREVIEW_REPEATS = 200
"""Calls of `trips.build_rules_preview` in one nightly run at most; the fleets left wait for the next night."""
BILLING_PAGE = 50
"""`p_limit` of every billing job, its cap (billing spec 6, L7): each row of a page takes one subtransaction id, and
50 stays inside the backend's cache of 64, so a page never makes every snapshot in the cluster look further."""
BILLING_CHECKS = (
    "undecided_after_0600",
    "period_chain_broken",
    "paid_mismatch",
    "net_mismatch",
    "receipt_overallocated",
    "allocation_misplaced",
    "receipt_held_1d",
    "collection_unreceipted_5m",
    "collection_duplicate_mismatch",
    "set_aside",
    "pause_blocked_1h",
    "action_overdue_1h",
    "link_unbilled",
    "receipt_unverified_1h",
    "mpesa_unreconciled_48h",
    "approval_pending_1d",
    "solo_over_bound_1d",
    "solo_over_bound_7d",
    "cut_credit_mismatch",
    "issued_past_due",
    "skip_short_2d",
    "price_below_terms_7d",
    "price_below_terms_1h",
    "invoice_extended_7d",
    "invoice_extended_1h",
    "paybill_advertised_7d",
    "paybill_advertised_1h",
    "terms_lowered_7d",
    "terms_lowered_1h",
    "features_added_7d",
    "features_added_1h",
    "statement_unmatched_1h",
    "statement_conflict",
    "statement_pull_late_30m",
    "receipt_off_over_ceiling_7d",
    "receipt_off_over_ceiling_1h",
)
"""`billing.job_invariants`' names, in its order: the `check` label of `rada_billing_invariant_failing`, which ops'
alert rules name, so a rename goes to the procedure, this constant and the rules in one batch."""


@dataclass(frozen=True, slots=True)
class Services:
    payments: PaymentsJobs
    sweeper: InboxSweeper
    alerts: AlertsJobs
    engine: EngineStore
    core: CoreJobs
    devices: DeviceJobs
    places: PgPlaceStore
    fleet: FleetJobs
    billing: BillingJobs
    statements: StatementSource
    identity: IdentityJobs
    engines: EngineChoice | None = None
    push: PushGateway | None = None


def every(seconds: float) -> dict[str, object]:
    return {"schedule": Every(seconds), "jitter": min(seconds / 10, 30.0)}


def daily(hour: int, minute: int) -> dict[str, object]:
    return {"schedule": Daily(hour, minute), "jitter": DAILY_JITTER_S}


def scheduled(s: Settings, svc: Services, db: Db, metrics: WorkerMetrics, clock: Clock) -> list[Job]:
    grace = timedelta(seconds=s.worker_payment_alert_grace_seconds)
    lookback = timedelta(seconds=s.worker_payment_alert_lookback_seconds)
    pull = StatementPull(svc.billing, svc.statements, clock, BILLING_PAGE)
    settle = timedelta(seconds=s.worker_rerun_settle_seconds)
    budget = timedelta(seconds=s.worker_rerun_day_budget_seconds)
    rerun = RerunJob(PgRerun(db), limit=s.worker_rerun_batch, settle=settle, budget=budget, engines=svc.engines)
    learning_budget = timedelta(seconds=s.worker_route_learning_budget_seconds)
    learning = RouteLearningJob(
        LearningSources(svc.fleet, FleetLookups(db), svc.engine, PgRerun(db)),
        clock,
        limit=LEARNING_PAGE,
        budget=learning_budget,
    )
    preview = RulesPreviewJob(PgRulesPreview(db), clock, limit=PREVIEW_PAGE, budget=PREVIEW_BUDGET)
    receipts = PushReceiptsJob(svc.alerts, svc.push, limit=s.worker_push_receipts_batch)

    async def process_inbox(stop: asyncio.Event) -> object:
        return await svc.payments.process_inbox(limit=s.worker_inbox_batch)

    async def inbox_sweep(stop: asyncio.Event) -> object:
        return await svc.sweeper.run_once(s.worker_inbox_sweep_batch, stop)

    async def invariants(stop: asyncio.Event) -> object:
        return await check_invariants(svc.payments, metrics)

    async def payment_alerts(stop: asyncio.Event) -> object:
        return await svc.alerts.trip_payment_alerts(
            grace=grace, lookback=lookback, low_ratio=s.worker_payment_alert_low_ratio
        )

    async def tracker_silent(stop: asyncio.Event) -> object:
        return await svc.alerts.tracker_silent_by_rules(limit=SILENT_PAGE)

    async def idle_at_terminus(stop: asyncio.Event) -> object:
        return await svc.alerts.idle_at_terminus(limit=IDLE_PAGE)

    async def notifications_sweep(stop: asyncio.Event) -> object:
        return await svc.alerts.notifications_sweep()

    async def release_reservations(stop: asyncio.Event) -> object:
        return await svc.alerts.release_stale_sms_reservations(
            older_than=timedelta(seconds=s.worker_sms_reservation_stale_seconds)
        )

    async def close_stale_trips(stop: asyncio.Event) -> object:
        return await svc.engine.close_stale_trips(older_than=timedelta(hours=s.worker_stale_trip_hours))

    async def engine_behind(stop: asyncio.Event) -> object:
        return await svc.engine.engine_behind(
            behind_for=timedelta(minutes=s.worker_engine_behind_minutes), limit=ENGINE_BEHIND_PAGE
        )

    async def outbox_backlog(stop: asyncio.Event) -> object:
        return await export_backlog(db, metrics, clock)

    async def ensure_partitions(stop: asyncio.Event) -> object:
        return await check_partitions(svc.devices, metrics, s.worker_partitions_months_ahead)

    async def expected_takings(stop: asyncio.Event) -> object:
        return await svc.engine.refresh_expected_takings(limit=STAMP_PAGE)

    async def prune_alerts(stop: asyncio.Event) -> object:
        return await svc.alerts.prune(keep=timedelta(days=s.worker_alerts_keep_days), limit=PRUNE_PAGE)

    async def prune_events(stop: asyncio.Event) -> object:
        return await svc.core.prune_events(keep=timedelta(days=s.worker_events_keep_days), limit=PRUNE_PAGE)

    async def prune_places(stop: asyncio.Event) -> object:
        return await svc.places.prune(limit=PRUNE_PAGE)

    async def prune_learned_visits(stop: asyncio.Event) -> object:
        return await svc.fleet.prune_learned_visits(
            keep=timedelta(days=s.worker_learned_visits_keep_days), limit=PRUNE_PAGE
        )

    async def prune_rate_limits(stop: asyncio.Event) -> object:
        return await svc.identity.prune_rate_limits(keep=RATE_LIMITS_KEEP, limit=PRUNE_PAGE)

    async def prune_login_events(stop: asyncio.Event) -> object:
        return await svc.identity.prune_login_events(
            keep=timedelta(days=s.worker_login_events_keep_days), limit=PRUNE_PAGE
        )

    async def retention(stop: asyncio.Event) -> object:
        return await svc.devices.apply_retention(
            keep_months=s.worker_positions_keep_months, keep_raw_months=s.worker_raw_positions_keep_months
        )

    async def prune_device_events(stop: asyncio.Event) -> object:
        return await svc.devices.prune_device_events(keep_months=s.worker_positions_keep_months, limit=PRUNE_PAGE)

    async def prune_rejected(stop: asyncio.Event) -> object:
        return await svc.devices.prune_rejected(
            older_than=clock.now() - timedelta(days=s.worker_rejected_keep_days), limit=PRUNE_PAGE
        )

    async def issue_invoices(stop: asyncio.Event) -> object:
        return await svc.billing.issue_invoices(limit=BILLING_PAGE)

    async def apply_receipts(stop: asyncio.Event) -> object:
        return await svc.billing.apply_receipts(limit=BILLING_PAGE)

    async def invoice_reminders(stop: asyncio.Event) -> object:
        return await svc.billing.invoice_reminders(limit=BILLING_PAGE)

    async def billing_checks(stop: asyncio.Event) -> object:
        return await export_billing_checks(svc.billing, metrics)

    return [
        Job("payments.job_process_inbox", process_inbox, **every(s.worker_inbox_interval_seconds)),
        Job(
            "payments.inbox_sweep",
            inbox_sweep,
            repeat_while=lambda run: run.more,
            **every(s.worker_inbox_sweep_interval_seconds),
        ),
        Job("payments.job_invariants", invariants, **every(s.worker_invariants_interval_seconds)),
        Job("alerts.job_trip_payment_alerts", payment_alerts, **every(s.worker_payment_alerts_interval_seconds)),
        Job(
            "alerts.job_tracker_silent",
            tracker_silent,
            repeat_while=silent_full,
            **every(s.worker_tracker_silent_interval_seconds),
        ),
        Job(
            "alerts.job_idle_at_terminus",
            idle_at_terminus,
            repeat_while=idle_full,
            **every(s.worker_idle_at_terminus_interval_seconds),
        ),
        Job(
            "alerts.job_notifications_sweep",
            notifications_sweep,
            repeat_while=sweep_full,
            **every(s.worker_notifications_sweep_interval_seconds),
        ),
        Job(
            "alerts.job_release_stale_sms_reservations",
            release_reservations,
            **every(s.worker_sms_reservations_interval_seconds),
        ),
        Job(
            "alerts.push_receipts",
            receipts.run_once,
            repeat_while=lambda run: run.more,
            **every(s.worker_push_receipts_interval_seconds),
        ),
        Job("trips.job_close_stale_trips", close_stale_trips, **every(s.worker_stale_trips_interval_seconds)),
        Job(
            "trips.job_engine_behind",
            engine_behind,
            repeat_while=behind_full,
            **every(s.worker_engine_behind_interval_seconds),
        ),
        Job(
            "trips.rerun_late_records",
            counting(rerun.run_once, metrics, RERUN_LOOP, RERUN_OUTCOMES),
            repeat_while=lambda run: run.more,
            timeout=JOB_TIMEOUT_S + rerun.longest,
            **every(s.worker_rerun_interval_seconds),
        ),
        Job("core.outbox_backlog", outbox_backlog, **every(s.worker_backlog_interval_seconds)),
        Job(
            "billing.job_issue_invoices",
            issue_invoices,
            repeat_while=issue_full,
            **every(s.worker_billing_issue_interval_seconds),
        ),
        Job(
            "billing.job_apply_receipts",
            apply_receipts,
            repeat_while=receipts_full,
            **every(s.worker_billing_receipts_interval_seconds),
        ),
        Job(
            "billing.job_invoice_reminders",
            invoice_reminders,
            repeat_while=reminders_full,
            **every(s.worker_billing_reminders_interval_seconds),
        ),
        Job("billing.job_invariants", billing_checks, **every(s.worker_billing_invariants_interval_seconds)),
        Job("billing.verify_pull", pull.run, **every(s.worker_billing_pull_interval_seconds)),
        Job("telemetry.job_ensure_partitions", ensure_partitions, **daily(0, 10)),
        Job(
            "trips.learn_routes",
            counting(learning.run_once, metrics, LEARNING_LOOP, LEARNING_OUTCOMES),
            timeout=LEARNING_PAGE * learning_budget.total_seconds() + 2 * JOB_TIMEOUT_S,
            repeat_while=lambda run: learning_more(run, clock.now()),
            repeat_max=LEARNING_REPEATS,
            **daily(0, 20),
        ),
        Job(
            "trips.job_refresh_expected_takings",
            expected_takings,
            repeat_while=stamped_full,
            repeat_max=STAMP_REPEATS,
            **daily(0, 30),
        ),
        Job("alerts.job_prune", prune_alerts, repeat_while=pruned_full, **daily(0, 40)),
        Job("core.job_prune_events", prune_events, repeat_while=page_full, **daily(0, 50)),
        Job("telemetry.job_apply_retention", retention, **daily(1, 0)),
        Job("devices.job_prune_rejected", prune_rejected, repeat_while=page_full, **daily(1, 10)),
        Job("fleet.job_prune_place_cache", prune_places, repeat_while=page_full, **daily(1, 20)),
        Job("telemetry.job_prune_device_events", prune_device_events, repeat_while=page_full, **daily(1, 30)),
        Job("fleet.job_prune_learned_visits", prune_learned_visits, repeat_while=page_full, **daily(1, 40)),
        Job("identity.job_prune_rate_limits", prune_rate_limits, repeat_while=counters_full, **daily(1, 50)),
        Job("identity.job_prune_login_events", prune_login_events, repeat_while=page_full, **daily(2, 0)),
        Job(
            "trips.build_rules_preview",
            counting(preview.run_once, metrics, PREVIEW_LOOP, PREVIEW_OUTCOMES),
            timeout=PREVIEW_PAGE * PREVIEW_BUDGET.total_seconds() + 2 * JOB_TIMEOUT_S,
            repeat_while=preview_more,
            repeat_max=PREVIEW_REPEATS,
            **daily(2, 10),
        ),
    ]


class Counted(Protocol):
    @property
    def outcomes(self) -> Mapping[str, int]: ...


def counting[R: Counted](
    step: Callable[[asyncio.Event], Awaitable[R]], metrics: WorkerMetrics, loop: str, outcomes: Sequence[str]
) -> Callable[[asyncio.Event], Awaitable[R]]:
    """`step`, with each call's items counted by outcome under `loop` in `rada_worker_items_total`, every outcome's
    series at 0 from the start. A call the job's timeout cuts off counts none of its items; the job's failure counts
    the call."""
    metrics.items_started(loop, outcomes)

    @functools.wraps(step)
    async def run(stop: asyncio.Event) -> R:
        result = await step(stop)
        metrics.counted(loop, result.outcomes)
        return result

    return run


def sweep_full(run: Sweep) -> bool:
    return SWEEP_PAGE in (run.requeued, run.unknown, run.expired)


def silent_full(run: TrackerSilentRun) -> bool:
    """A full page means more silences may be waiting, even when an overlapping run raised some of them first."""
    return run.considered >= SILENT_PAGE


def idle_full(run: IdleRun) -> bool:
    return run.considered >= IDLE_PAGE


def behind_full(run: EngineBehind) -> bool:
    return run.raised >= ENGINE_BEHIND_PAGE


def pruned_full(run: Pruned) -> bool:
    return max(run.notifications, run.reservations, run.reports) >= PRUNE_PAGE


def counters_full(run: CountersPruned) -> bool:
    return max(run.hits, run.budgets) >= PRUNE_PAGE


def stamped_full(run: Refreshed) -> bool:
    return run.stamped >= STAMP_PAGE


def page_full(deleted: int) -> bool:
    return deleted >= PRUNE_PAGE


def learning_more(run: LearningRun, now: datetime) -> bool:
    """A full page, and the night has room for the next tenant: none starts at `LEARNING_UNTIL` or after."""
    return run.more and now.astimezone(UTC).time() < LEARNING_UNTIL


def preview_more(run: PreviewRun) -> bool:
    return run.more


def issue_full(run: IssueRun) -> bool:
    """Openings, decided boundaries (marks included) and set-aside accounts each took a page slot."""
    return run.opened + run.decided + run.set_aside >= BILLING_PAGE


def receipts_full(run: ReceiptsRun) -> bool:
    return run.receipted + run.unwound + run.set_aside >= BILLING_PAGE


def reminders_full(run: RemindersRun) -> bool:
    """Every account taken had something due, so a full take means more may be waiting."""
    return run.taken >= BILLING_PAGE


async def check_invariants(payments: PaymentsJobs, metrics: WorkerMetrics) -> dict[str, int]:
    """Each invariant as a gauge an alert can read; a failing one is logged by name only (its detail stays in the
    database, where `payments.job_invariants` shows it)."""
    results = await payments.invariants()
    for r in results:
        metrics.invariant_ok.labels(r.name).set(1 if r.ok else 0)
        if not r.ok:
            log.error("payments invariant failing", extra={"event": "payments.invariant_failed", "invariant": r.name})
    return {"checked": len(results), "failing": sum(not r.ok for r in results)}


async def export_billing_checks(billing: BillingJobs, metrics: WorkerMetrics) -> dict[str, int]:
    """Each billing check as `rada_billing_invariant_failing{check}`, replaced as a whole each run, so a check the
    database stops returning stops being reported. A name outside `BILLING_CHECKS` is logged and not exported, which
    keeps the label bounded. The checks failing are logged as one warning of names and counts: the alert rules, not
    this line, say which matter (an alert-only `_7d` row stays above 0 for a week)."""
    rows = await billing.invariants()
    known = [r for r in rows if r.check_name in BILLING_CHECKS]
    if unknown := sorted({r.check_name for r in rows} - set(BILLING_CHECKS)):
        log.error("billing checks outside the names", extra={"event": "billing.check_unknown", "checks": unknown})
    if missing := sorted(set(BILLING_CHECKS) - {r.check_name for r in known}):
        log.error("billing checks not returned", extra={"event": "billing.check_missing", "checks": missing})
    replace(metrics.billing_failing, {r.check_name: r.failing for r in known})
    failing = {r.check_name: r.failing for r in known if r.failing}
    if failing:
        log.warning("billing checks failing", extra={"event": "billing.checks_failing", "checks": failing})
    return {"checked": len(known), "failing": len(failing)}


async def check_partitions(devices: DeviceJobs, metrics: WorkerMetrics, months_ahead: int) -> dict[str, int]:
    created = await devices.ensure_partitions(months_ahead=months_ahead)
    status = await devices.partition_status()
    for p in status:
        metrics.partition_months_ahead.labels(p.relation).set(p.months_ahead)
        metrics.partition_default_rows.labels(p.relation).set(p.default_rows)
    return {"created": created, "relations": len(status)}


async def export_backlog(db: Db, metrics: WorkerMetrics, clock: Clock) -> dict[str, int]:
    """Every consumer's backlog, oldest pending age and parked events. The series are replaced as a whole, so a
    retired consumer stops being reported."""
    rows = await backlog(db)
    now = clock.now()
    ops = metrics.ops
    replace(ops.outbox_backlog, {b.consumer: b.backlog for b in rows})
    replace(
        ops.outbox_oldest,
        {b.consumer: max(0.0, (now - b.oldest_pending).total_seconds()) if b.oldest_pending else 0.0 for b in rows},
    )
    replace(ops.outbox_parked, {b.consumer: b.parked for b in rows})
    return {"consumers": len(rows), "backlog": sum(b.backlog for b in rows), "parked": sum(b.parked for b in rows)}
