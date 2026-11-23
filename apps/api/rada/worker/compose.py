"""The worker's composition root: the only place its adapters are built and its services wired to their loops."""

import logging
import math
import os
import random
import re
import socket
from collections.abc import Mapping
from datetime import timedelta
from typing import get_args
from uuid import UUID

from rada.adapters import geocoder as geocoders, payments, push as pushes, sms
from rada.adapters.clock import SystemClock
from rada.adapters.clock.port import Clock
from rada.adapters.geocoder.pg_store import PgPlaceStore
from rada.adapters.geocoder.port import Geocoder
from rada.adapters.payments import PaymentSource, StatementSource
from rada.adapters.retry import NO_RETRY
from rada.adapters.sms import PgCostMeter, SmsGateway
from rada.adapters.sms.wording import SmsWordings
from rada.alerts.jobs import AlertsJobs
from rada.alerts.models import Outcome
from rada.alerts.notices import Notices
from rada.alerts.sender import FaultStep, NoticeSender, SendRun, max_claim
from rada.billing.jobs import BillingJobs
from rada.core.db import Db, command_timeout_s
from rada.core.maintenance import CoreJobs
from rada.core.outbox import HANDLER_TIMEOUT_S, Outbox
from rada.core.settings import Settings
from rada.devices.jobs import DeviceJobs
from rada.fleet.jobs import FleetJobs
from rada.fleet.lookups import FleetLookups
from rada.identity.jobs import IdentityJobs
from rada.payments.inbox import PaymentsInbox
from rada.payments.intake import InboxSweeper, PaymentIntake
from rada.payments.jobs import PaymentsJobs
from rada.trips.engine_store import EngineStore
from rada.trips.engines import per_tenant
from rada.trips.runner import (
    CALLS_OUTSIDE_BUDGET,
    OUTCOMES as ENGINE_OUTCOMES,
    EngineRun,
    TripRunner,
    ZoneLookup,
)
from rada.trips.telemetry import PositionReader
from rada.trips.zones import ZoneSet
from rada.worker.consumer import CONSUMER_OUTCOMES, Consumer, consumer_counts
from rada.worker.jobs import Services, scheduled
from rada.worker.loop import Loop
from rada.worker.metrics import OpsMetrics, WorkerMetrics
from rada.worker.phone_notice import CONSUMER as PHONE_NOTICE, OldNumberNotice, held_back
from rada.worker.places import CONSUMER as PLACES, NAME_TIMEOUT_S, PlaceLearner
from rada.worker.scheduler import JobRunner
from rada.worker.security_notice import CONSUMER as SECURITY_NOTICE, OUTCOMES as NOTICE_OUTCOMES, SecurityNotice
from rada.worker.supervisor import Supervisor

log = logging.getLogger("rada.worker.compose")

INBOX_SOURCES = {"daraja_c2b": "daraja", "daraja_billing": "daraja"}
"""Which payment adapter judges each inbox source the sweeper can meet. Rada's own paybill (billing) gets the same C2B
confirmation body on its own URL, so the Daraja adapter reads both (`docs/integrations/daraja.md`, the billing door)."""
MARK_MARGIN_S = 10
"""What a lease keeps beyond the send deadline, for `begin_send` and the mark."""
SENDER_OUTCOMES = (*get_args(Outcome), "skipped", "released", *(f"fault_{step}" for step in get_args(FaultStep)))
NOTICE_LOOP = "security_notice"
"""The `loop` label the security notice's `NOTICE_OUTCOMES` count under, one item per told-of alert."""


def compose(
    s: Settings,
    db: Db,
    metrics: OpsMetrics,
    *,
    clock: Clock | None = None,
    gateway: SmsGateway | None = None,
    security_gateway: SmsGateway | None = None,
    sources: Mapping[str, PaymentSource] | None = None,
    statements: StatementSource | None = None,
    geocoder: Geocoder | None = None,
    rng: random.Random | None = None,
) -> Supervisor:
    """`db` is the `rada_worker` pool. Both SMS gateways are composed with the durable meter, so the budget holds
    across restarts: notifications send as `notice`, and the warning to an old number and the security alerts as
    `security`, which may use the notice share's reserve, so an owner-alert storm cannot hold a warning back. This is
    the only place `security` is bound. The geocoder is composed with the durable place cache. The statement source
    makes one attempt a page (`NO_RETRY`): a retry would not fit the Pull job's timeout, and the next run pulls the
    range again. The supervisor closes the gateways composed here when it stops. `gateway`, `security_gateway`,
    `sources`, `statements` and `geocoder` replace the configured adapters in tests only, and stay their caller's to
    close."""
    check(s)
    clock = clock or SystemClock()
    rng = rng or random.Random()
    wm = WorkerMetrics(metrics)
    meter = PgCostMeter(db, clock)
    closers = []
    if gateway is None:
        gateway = sms.select(s, meter=meter, purpose="notice", clock=clock)
        closers.append(gateway.aclose)
    if security_gateway is None:
        security_gateway = sms.select(s, meter=meter, purpose="security", clock=clock)
        closers.append(security_gateway.aclose)
    push = None if s.push_gateway == "none" else pushes.select(s)
    if (close_push := getattr(push, "aclose", None)) is not None:
        closers.append(close_push)
    sources = payments.select(s, clock=clock) if sources is None else sources
    statements = statements or payments.select_statement_source(s, clock=clock, retry=NO_RETRY)

    engine_store = EngineStore(db)
    svc = Services(
        payments=PaymentsJobs(db),
        sweeper=InboxSweeper(db, PaymentIntake(PaymentsInbox(db), inbox_sources(sources))),
        alerts=AlertsJobs(db),
        engine=engine_store,
        core=CoreJobs(db),
        devices=DeviceJobs(db),
        places=PgPlaceStore(db, clock),
        fleet=FleetJobs(db),
        billing=BillingJobs(db),
        statements=statements,
        identity=IdentityJobs(db),
        engines=per_tenant(engine_store.engine_version, engine_store.thresholds),
        push=push,
    )
    geocoder = geocoder or geocoders.select(s, clock=clock, store=svc.places)
    jobs = scheduled(s, svc, db, wm, clock)
    off = set(s.worker_jobs_off)
    if unknown := sorted(off - {j.name for j in jobs}):
        raise ValueError(f"worker_jobs_off_unknown: {', '.join(unknown)}")
    if off:
        log.warning("jobs switched off", extra={"event": "worker.jobs_off", "jobs": sorted(off)})

    wordings = SmsWordings(db)
    sender = NoticeSender(
        Notices(db),
        gateway,
        clock,
        wordings=wordings,
        concurrency=s.worker_sender_concurrency,
        send_deadline=s.worker_sender_deadline_seconds,
        push=push,
    )
    name = s.worker_name or default_name()

    async def send(stop):
        return await sender.run_once(name, s.worker_sender_batch, s.worker_sender_lease_seconds, stop)

    zones = engine_zones(FleetLookups(db))
    budget = timedelta(seconds=s.worker_engine_vehicle_budget_seconds)
    runner = TripRunner(
        svc.engine, PositionReader(db), zones, budget=budget, page=s.worker_engine_page, engines=svc.engines
    )

    async def engine(stop):
        return await runner.run_once(s.worker_engine_batch, s.worker_engine_concurrency, stop)

    learner = PlaceLearner(svc.fleet, geocoder, clock)
    places = Consumer(
        Outbox(db, PLACES, learner.handlers, max_attempts=s.worker_outbox_max_attempts),
        batch=places_batch(s),
        clock=clock,
        metrics=wm,
    )
    notice = OldNumberNotice(svc.identity, security_gateway, wordings)
    phone_notice = Consumer(
        Outbox(db, PHONE_NOTICE, notice.handlers, max_attempts=s.worker_outbox_max_attempts, transient=held_back),
        batch=one_send_each_batch(s),
        clock=clock,
        metrics=wm,
    )
    alerts = SecurityNotice(
        svc.identity,
        security_gateway,
        wordings,
        clock,
        quiet=timedelta(seconds=s.worker_security_notice_quiet_seconds),
        always=s.worker_security_notice_always,
        tally=wm.tally(NOTICE_LOOP, NOTICE_OUTCOMES),
    )
    security_notice = Consumer(
        Outbox(db, SECURITY_NOTICE, alerts.handlers, max_attempts=s.worker_outbox_max_attempts, transient=held_back),
        batch=one_send_each_batch(s),
        clock=clock,
        metrics=wm,
    )

    loops = [
        Loop(
            "sender",
            send,
            interval=s.worker_sender_interval_seconds,
            timeout=s.worker_step_timeout_seconds,
            clock=clock,
            metrics=wm,
            rng=rng,
            report=send_counts,
            outcomes=SENDER_OUTCOMES,
        ),
        Loop(
            "engine",
            engine,
            interval=s.worker_engine_interval_seconds,
            timeout=s.worker_step_timeout_seconds,
            clock=clock,
            metrics=wm,
            rng=rng,
            report=engine_counts,
            outcomes=ENGINE_OUTCOMES,
        ),
        *(
            Loop(
                c.name,
                c.step,
                interval=s.worker_outbox_interval_seconds,
                timeout=s.worker_step_timeout_seconds,
                clock=clock,
                metrics=wm,
                rng=rng,
                report=consumer_counts,
                outcomes=CONSUMER_OUTCOMES,
            )
            for c in (places, phone_notice, security_notice)
        ),
    ]
    runners = [JobRunner(j, clock, wm, rng) for j in jobs if j.name not in off]
    return Supervisor([*loops, *runners], wm, closers)


def check(s: Settings) -> None:
    """Refuses settings under which the sender could lose a claim or a reservation mid-send (ADR-0034 section 3).

    A row late in a batch must begin before its lease runs out: at most `max_claim` rows a claim, the sender's own
    rule. A lease shorter than a send would let the sweep mark a
    row `unknown` while it is still being sent. A pass must end inside the loop's step timeout, and a reservation
    must outlive a send, or the stale-reservation job releases budget a send still holds. A place lookup must fit
    twice in a step, or no places batch could end inside it. A parked tracker's silence is never shorter than a
    running one's. An engine call's step must outlast a vehicle's budget and the calls the runner makes outside it,
    each at the worker's command timeout, or a vehicle that always runs over is cancelled before it is set aside
    and heads every work list. The pool's waits are left out: up to `ACQUIRE_TIMEOUT_S` to take a connection and as
    long to hand it back, on each of those calls and on the batch the budget cancels. They add up only while every
    such call nears the statement limit, and the vehicle is set aside once the database answers quickly again.

    `radactl ops env-check` calls this before a deploy and prints only the text before the first colon, so each
    refusal is a `ValueError` of "code" or "code: detail"."""
    if s.worker_step_timeout_seconds < 2 * NAME_TIMEOUT_S:
        raise ValueError("places_lookup_exceeds_step_timeout")
    deadline = s.worker_sender_deadline_seconds
    most = max_claim(s.worker_sender_concurrency, deadline, s.worker_sender_lease_seconds)
    if s.worker_sender_batch > most:
        raise ValueError(f"sender_claim_exceeds_lease: batch {s.worker_sender_batch} > {most}")
    if s.worker_sender_lease_seconds < deadline + MARK_MARGIN_S:
        raise ValueError("sender_lease_shorter_than_send")
    waves = math.ceil(s.worker_sender_batch / s.worker_sender_concurrency)
    if waves * (deadline + MARK_MARGIN_S) >= s.worker_step_timeout_seconds:
        raise ValueError("sender_pass_exceeds_step_timeout")
    if s.worker_sms_reservation_stale_seconds < 2 * deadline:
        raise ValueError("sms_reservation_window_shorter_than_send")
    if s.worker_tracker_parked_minutes < s.worker_tracker_silent_minutes:
        raise ValueError("tracker_parked_shorter_than_silent")
    outside = CALLS_OUTSIDE_BUDGET * command_timeout_s(s.db_worker_statement_timeout_ms)
    if s.worker_engine_vehicle_budget_seconds + outside >= s.worker_step_timeout_seconds:
        raise ValueError("engine_vehicle_budget_exceeds_step_timeout")


def places_batch(s: Settings) -> int:
    """The places consumer's claim: at most what can be named, one bounded lookup each, in half a step, so even a
    slow provider ends a batch, and acks it, inside the step timeout."""
    return max(1, min(s.worker_outbox_batch, int(s.worker_step_timeout_seconds // (2 * NAME_TIMEOUT_S))))


def one_send_each_batch(s: Settings) -> int:
    """A claim for a consumer that sends one SMS an event: each handler may run to the outbox's handler timeout, so
    the batch is what fits in half a step."""
    return max(1, min(s.worker_outbox_batch, int(s.worker_step_timeout_seconds // (2 * HANDLER_TIMEOUT_S))))


def inbox_sources(sources: Mapping[str, PaymentSource]) -> dict[str, PaymentSource]:
    return {inbox: sources[adapter] for inbox, adapter in INBOX_SOURCES.items() if adapter in sources}


def default_name() -> str:
    """`host:pid`, in the grammar `notification_claim_batch` accepts."""
    host = re.sub(r"[^A-Za-z0-9_.-]", "-", socket.gethostname())[:50] or "worker"
    return f"{host}:{os.getpid()}"


def engine_zones(lookups: FleetLookups) -> ZoneLookup:
    """A tenant's published zones as the engine reads them; a tenant with none published runs on an empty set."""

    async def zones(tenant: UUID) -> ZoneSet:
        z = await lookups.zone_set_for_engine(tenant)
        return ZoneSet.empty() if z is None else ZoneSet.from_engine_row(z.version, z.zones, z.routes)

    return zones


def engine_counts(run: EngineRun) -> dict[str, int]:
    return dict(run.outcomes)


def send_counts(run: SendRun) -> dict[str, int]:
    tally = dict(run.outcomes)
    tally.update(skipped=run.skipped, released=run.released)
    tally.update({f"fault_{step}": n for step, n in run.faults.items()})
    return tally
