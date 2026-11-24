import asyncio
import inspect
import json
import os
import re
from dataclasses import asdict
from uuid import uuid4

import pytest
from pydantic import ValidationError

from rada.adapters.clock import FakeClock
from rada.adapters.errors import AdapterConfigError
from rada.adapters.geocoder import cell_for
from rada.adapters.payments import select_one
from rada.adapters.push import ExpoPush, FakePushGateway
from rada.adapters.retry import NO_RETRY
from rada.adapters.sms.fake import FakeSmsGateway
from rada.alerts.models import Claimed
from rada.alerts.sender import SendRun
from rada.core.errors import DbUnavailable, NotFound
from rada.core.settings import Settings
from rada.fleet.lookups import FleetLookups
from rada.ops.metrics import Metrics
from rada.trips.runner import OUTCOMES as ENGINE_OUTCOMES
from rada.worker import Supervisor, compose
from rada.worker.compose import (
    SENDER_OUTCOMES,
    check,
    default_name,
    engine_zones,
    inbox_sources,
    one_send_each_batch,
    places_batch,
    send_counts,
)
from rada.worker.loop import Loop
from tests.contract import RecordingDb
from tests.trips.test_runner import IMEI_1, IMEI_2, IMEI_3, TENANT_A, V1, V2, V3, journey, rows_of, work
from tests.worker.support import AT, PHONE, records, sample

WORKER_NAME = re.compile(r"^[A-Za-z0-9:_.-]{1,64}$")
RESERVED = {"allowed": True, "refusal": None, "spent_cents": 0, "messages": 0, "retry_after": None}
STAFF_PHONE = "+254712000009"


def claimed(n: int = 1) -> dict:
    return asdict(
        Claimed(
            n, uuid4(), uuid4(), "sms", "install.vehicle_live", {"plate": "KDA 123X"}, 0, None, f"ntf:{n}", PHONE, 77
        )
    )


def worker_db(rows: list[dict]) -> RecordingDb:
    return RecordingDb(
        "rada_worker",
        {
            "alerts.notification_claim_batch": rows,
            "alerts.notification_begin_send": None,
            "alerts.sms_budget_reserve_notice": RESERVED,
            "alerts.sms_budget_reserve_security": RESERVED,
            "alerts.sms_budget_settle": None,
            "alerts.notification_mark": "sent",
        },
    )


def built(s: Settings | None = None, db: RecordingDb | None = None, ops: Metrics | None = None) -> Supervisor:
    ops = ops or Metrics("worker")
    return compose(s or Settings(), db or RecordingDb("rada_worker"), ops, clock=FakeClock(AT), sources={})


def loop_named(sup: Supervisor, name: str) -> Loop:
    (lp,) = [p for p in sup.parts if p.name == name]
    assert isinstance(lp, Loop)
    return lp


def sender_loop(sup: Supervisor) -> Loop:
    return loop_named(sup, "sender")


THRESHOLDS = {
    "version": 1,
    "zone_debounce_pings": 2,
    "stopped_below_kmh": 5,
    "first_checkpoint_window_s": 600,
    "confirm_travel_m": 1000,
    "timeout_fallback_s": 10800,
    "min_sats": 4,
    "max_hdop": None,
    "jump_kmh": 180,
    "jump_min_m": 200,
    "max_gap_s": 1800,
    "stop_min_s": 20,
    "checkpoint_radius_m": 100,
    "checkpoint_ratio_completed": 0.8,
}
"""The starting thresholds migration 0054 seeds."""


def engine_db(io: str | None = None) -> RecordingDb:
    rows = rows_of(IMEI_1, journey())
    if io is not None:
        rows = [{**r, "io": io} for r in rows]
    return RecordingDb(
        "rada_worker",
        {
            "trips.engine_work_list": [work(V1, TENANT_A, IMEI_1)],
            "fleet.zone_set_for_engine": [],
            "trips.engine_state_get": [],
            "telemetry.positions_since": rows,
            "trips.thresholds_active": THRESHOLDS,
        },
    )


def thresholds_reads(db: RecordingDb) -> int:
    return sum(fn == "trips.thresholds_active" for fn, _ in db.calls)


def test_the_defaults_compose_a_sender_loop_an_engine_loop_the_three_consumers_and_every_job():
    sup = built()
    assert sup.names[:5] == [
        "sender",
        "engine",
        "outbox:worker.places",
        "outbox:worker.phone_notice",
        "outbox:worker.security_notice",
    ]
    assert set(sup.names[5:]) == {
        "payments.job_process_inbox",
        "payments.inbox_sweep",
        "payments.job_invariants",
        "alerts.job_trip_payment_alerts",
        "alerts.job_tracker_silent",
        "alerts.job_notifications_sweep",
        "alerts.job_release_stale_sms_reservations",
        "alerts.push_receipts",
        "trips.job_close_stale_trips",
        "trips.job_engine_behind",
        "trips.rerun_late_records",
        "core.outbox_backlog",
        "billing.job_issue_invoices",
        "billing.job_apply_receipts",
        "billing.job_invoice_reminders",
        "billing.job_invariants",
        "billing.verify_pull",
        "telemetry.job_ensure_partitions",
        "trips.learn_routes",
        "trips.job_refresh_expected_takings",
        "alerts.job_prune",
        "core.job_prune_events",
        "telemetry.job_apply_retention",
        "devices.job_prune_rejected",
        "fleet.job_prune_place_cache",
        "telemetry.job_prune_device_events",
        "fleet.job_prune_learned_visits",
        "identity.job_prune_rate_limits",
        "identity.job_prune_login_events",
    }


def test_the_pull_job_reads_the_statement_source_with_one_attempt_a_page():
    (runner,) = [p for p in built().parts if p.name == "billing.verify_pull"]
    assert runner.job.run.__self__.source.policy == NO_RETRY


def production(**kw) -> Settings:
    return Settings(environment="production", geocoder="none", _env_file=None, **kw)


def composed(s: Settings) -> Supervisor:
    """The start-up path: compose builds the payment sources and the statement source from settings."""
    return compose(s, RecordingDb("rada_worker"), Metrics("worker"), clock=FakeClock(AT))


def test_production_with_payments_off_starts_and_pulls_the_empty_statement():
    (runner,) = [p for p in composed(production(payment_sources=["none"])).parts if p.name == "billing.verify_pull"]
    assert runner.job.run.__self__.source.name == "none"


def test_production_on_the_default_fake_payment_source_refuses_to_start():
    with pytest.raises(AdapterConfigError) as e:
        composed(production())
    assert e.value.code == "fake_payment_source_in_production"


def closed_turn_back(event_id: int, trip, tenant, vehicle) -> dict:
    payload = {
        "trip_id": str(trip),
        "tenant_id": str(tenant),
        "vehicle_id": str(vehicle),
        "reason": "turned_back",
        "ended_at": "2026-10-23T00:40:00.000000+00:00",
        "end": {"lat": -1.28333, "lon": 36.81667},
    }
    return {
        "id": event_id,
        "aggregate": f"vehicle:{vehicle}",
        "type": "trips.trip_closed",
        "payload": json.dumps(payload),
        "created_at": AT,
    }


async def test_the_places_loop_registers_at_the_head_names_through_the_place_cache_counts_the_visit_and_acks_it():
    trip, tenant, vehicle = uuid4(), uuid4(), uuid4()
    db = RecordingDb(
        "rada_worker",
        {
            "core.events_claim": [closed_turn_back(41, trip, tenant, vehicle)],
            "core.events_claim_unparked": [],
            "fleet.place_cache_get": None,
            "fleet.learned_place_observe": {"place_id": uuid4(), "is_new": True, "visits": 1},
        },
    )
    lp = loop_named(built(db=db), "outbox:worker.places")
    assert await lp.run_once(asyncio.Event()) == Settings().worker_outbox_interval_seconds
    assert db.args_of("core.events_register") == ("worker.places", "head")
    cell = cell_for(-1.28333, 36.81667)
    assert db.args_of("fleet.place_cache_get") == ("fake", cell.size, cell.lat, cell.lon)
    observed = db.args_of("fleet.learned_place_observe")
    assert observed[:7] == (tenant, vehicle, trip, "turn", cell.size, cell.lat, cell.lon)
    assert observed[10].startswith("Grid ")
    assert db.args_of("fleet.place_cache_put")[6] == observed[10]
    assert db.args_of("core.events_ack") == ("worker.places", 41)


def phone_changed(event_id: int, user) -> dict:
    payload = {"user_id": str(user), "old_last3": "678", "new_last3": "432"}
    return {
        "id": event_id,
        "aggregate": f"user:{user}",
        "type": "identity.phone_changed",
        "payload": json.dumps(payload),
        "created_at": AT,
    }


def security_alert(event_id: int, staff) -> dict:
    payload = {"rule": "sms_wording_changed", "severity": "high", "notify": [str(staff)]}
    return {
        "id": event_id,
        "aggregate": "security:sms_wording_changed",
        "type": "security.alert",
        "payload": json.dumps(payload),
        "created_at": AT,
    }


def noticed_db(user, staff, rows: list[dict] | None = None) -> RecordingDb:
    """Each consumer claims its own stream: the old-number notice event 43, the security alert event 44."""
    streams = {"worker.phone_notice": [phone_changed(43, user)], "worker.security_notice": [security_alert(44, staff)]}
    db = worker_db(rows or [])
    db.script |= {
        "core.events_claim": lambda consumer, _limit: streams.get(consumer, []),
        "core.events_claim_unparked": [],
        "identity.phone_change_notice": {"old_phone": PHONE, "new_phone": "+254798765432", "completed_at": AT},
        "identity.security_alert_recipients": [{"user_id": staff, "phone": STAFF_PHONE}],
    }
    return db


async def test_the_phone_notice_loop_tells_the_old_number_through_the_security_gateway_and_acks_it():
    user = uuid4()
    db = noticed_db(user, uuid4())
    security = FakeSmsGateway()
    sup = compose(Settings(), db, Metrics("worker"), clock=FakeClock(AT), sources={}, security_gateway=security)
    lp = loop_named(sup, "outbox:worker.phone_notice")
    assert await lp.run_once(asyncio.Event()) == Settings().worker_outbox_interval_seconds
    assert db.args_of("core.events_register") == ("worker.phone_notice", "head")
    assert db.args_of("identity.phone_change_notice") == (user,)
    assert db.args_of("core.sms_wording_get") == ("identity.phone_changed",)
    assert [(s.to, s.idempotency_key) for s in security.sent] == [(PHONE, "phone_changed:43")]
    assert db.args_of("core.events_ack") == ("worker.phone_notice", 43)


async def test_only_the_old_number_warning_and_security_alerts_send_through_the_security_gateway():
    staff = uuid4()
    db = noticed_db(uuid4(), staff, [claimed()])
    notices, security = FakeSmsGateway(), FakeSmsGateway()
    sup = compose(
        Settings(), db, Metrics("worker"), clock=FakeClock(AT), sources={}, gateway=notices, security_gateway=security
    )
    for name in ("sender", "outbox:worker.phone_notice", "outbox:worker.security_notice"):
        await loop_named(sup, name).run_once(asyncio.Event())
    assert [s.idempotency_key for s in notices.sent] == ["ntf:1"]
    assert [(s.to, s.idempotency_key) for s in security.sent] == [
        (PHONE, "phone_changed:43"),
        (STAFF_PHONE, f"security_alert:44:{staff}"),
    ]


@pytest.mark.parametrize(
    ("consumer", "key"),
    [("worker.phone_notice", "phone_changed:43"), ("worker.security_notice", "security_alert:44:{staff}")],
)
async def test_the_configured_security_gateway_reserves_through_the_workers_security_entry_only(consumer, key):
    staff = uuid4()
    db = noticed_db(uuid4(), staff)
    await loop_named(built(db=db), f"outbox:{consumer}").run_once(asyncio.Event())
    key = key.format(staff=staff)
    assert db.args_of("alerts.sms_budget_reserve_security")[0] == key
    assert db.args_of("alerts.sms_budget_settle")[::2] == (key, "accepted")
    assert "alerts.sms_budget_reserve_notice" not in {fn for fn, _ in db.calls}


async def test_a_closing_worker_closes_the_gateways_it_composed_and_leaves_a_passed_one_to_its_caller(monkeypatch):
    made: dict[str, list[FakeSmsGateway]] = {"notice": [], "security": []}

    def select(s, *, meter, purpose, clock):
        made[purpose].append(FakeSmsGateway())
        return made[purpose][-1]

    monkeypatch.setattr("rada.adapters.sms.select", select)
    await built().close()
    passed = FakeSmsGateway()
    db = RecordingDb("rada_worker")
    await compose(Settings(), db, Metrics("worker"), clock=FakeClock(AT), sources={}, security_gateway=passed).close()
    assert {p: [g.closed for g in gs] for p, gs in made.items()} == {"notice": [True, True], "security": [True]}
    assert passed.closed is False


def test_the_phone_notice_claims_only_what_fits_half_a_step():
    assert one_send_each_batch(Settings()) == 5
    assert one_send_each_batch(Settings(worker_outbox_batch=3)) == 3
    assert one_send_each_batch(Settings(worker_step_timeout_seconds=20)) == 1


async def test_a_trip_the_database_does_not_know_is_parked_after_the_configured_attempts_and_the_stream_goes_on():
    def refuse(*_):
        raise NotFound("no trip", code="trip_not_found")

    db = RecordingDb(
        "rada_worker",
        {
            "core.events_claim": [closed_turn_back(42, uuid4(), uuid4(), uuid4())],
            "core.events_claim_unparked": [],
            "fleet.place_cache_get": None,
            "fleet.learned_place_observe": refuse,
        },
    )
    ops = Metrics("worker")
    lp = loop_named(built(Settings(worker_outbox_max_attempts=2), db, ops), "outbox:worker.places")
    for _ in range(2):
        await lp.run_once(asyncio.Event())
    assert db.args_of("core.events_park") == ("worker.places", 42, 2, "trip_not_found")
    assert sample(ops, "rada_worker_outbox_parked_total", consumer="worker.places") == 1


@pytest.mark.parametrize(
    ("kw", "batch"),
    [
        ({}, 15),
        ({"worker_step_timeout_seconds": 60}, 3),
        ({"worker_step_timeout_seconds": 20}, 1),
        ({"worker_outbox_batch": 5}, 5),
    ],
)
def test_a_places_batch_is_what_can_be_named_in_half_a_step(kw, batch):
    assert places_batch(Settings(**kw)) == batch


def test_a_step_too_short_for_two_place_lookups_is_refused_at_start_up():
    with pytest.raises(ValueError, match="places_lookup_exceeds_step_timeout"):
        built(Settings(worker_step_timeout_seconds=19))


def test_learned_visits_are_kept_at_least_the_databases_floor():
    assert Settings().worker_learned_visits_keep_days == 180
    with pytest.raises(ValidationError):
        Settings(worker_learned_visits_keep_days=29)


@pytest.mark.parametrize("days", [29, 731])
def test_login_events_are_kept_inside_the_databases_range(days):
    assert Settings().worker_login_events_keep_days == 90
    assert Settings(worker_login_events_keep_days=730).worker_login_events_keep_days == 730
    with pytest.raises(ValidationError):
        Settings(worker_login_events_keep_days=days)


async def test_a_sender_pass_claims_as_this_worker_and_sends_through_the_durable_notice_meter():
    db = worker_db([claimed()])
    lp = sender_loop(built(Settings(worker_name="droplet-1:worker"), db))
    assert await lp.run_once(asyncio.Event()) == 5.0
    fns = [fn for fn, _ in db.calls]
    assert fns == [
        "alerts.notification_claim_batch",
        "alerts.notification_begin_send",
        "core.sms_wording_get",
        "alerts.sms_budget_reserve_notice",
        "alerts.sms_budget_settle",
        "alerts.notification_mark",
    ]
    assert db.args_of("alerts.notification_claim_batch") == ("droplet-1:worker", 4, 120)
    assert db.args_of("alerts.notification_mark")[2] == "sent"


async def test_a_full_claim_is_followed_by_another_pass_at_once():
    lp = sender_loop(built(db=worker_db([claimed(n) for n in range(1, 5)])))
    assert await lp.run_once(asyncio.Event()) == 0.0


async def test_a_stopping_sender_hands_every_unbegun_row_back_to_the_queue_and_marks_none():
    db = worker_db([claimed(1), claimed(2)])
    db.script["alerts.notification_release"] = None
    ops = Metrics("worker")
    stop = asyncio.Event()
    stop.set()
    await sender_loop(built(db=db, ops=ops)).run_once(stop)
    assert [a[0] for fn, a in db.calls if fn == "alerts.notification_release"] == [1, 2]
    assert not {fn for fn, _ in db.calls} & {"alerts.notification_begin_send", "alerts.notification_mark"}
    assert sample(ops, "rada_worker_items_total", loop="sender", outcome="released") == 2


async def test_an_engine_pass_feeds_each_listed_vehicle_its_segment_with_the_configured_page_and_counts_it():
    db, ops = engine_db(), Metrics("worker")
    lp = loop_named(built(Settings(worker_engine_batch=2, worker_engine_page=300), db, ops), "engine")
    assert await lp.run_once(asyncio.Event()) == 10.0, "a short page waits the interval"
    assert db.args_of("trips.engine_work_list") == (2,)
    assert db.args_of("fleet.zone_set_for_engine") == (TENANT_A,)
    assert db.args_of("telemetry.positions_since") == (IMEI_1, work(V1, TENANT_A, IMEI_1)["after"], 300)
    assert db.args_of("trips.engine_apply")[0] == V1
    assert sample(ops, "rada_worker_items_total", loop="engine", outcome="applied") == 1


async def test_an_engine_pass_writes_under_version_2_on_the_thresholds_read_once_for_the_pass():
    db = engine_db()
    lp = loop_named(built(db=db), "engine")
    await lp.run_once(asyncio.Event())
    assert db.args_of("trips.engine_apply")[4] == 2
    assert thresholds_reads(db) == 1


async def test_an_engine_pass_with_no_work_never_reads_the_thresholds():
    db = engine_db()
    db.script["trips.engine_work_list"] = []
    lp = loop_named(built(db=db), "engine")
    assert await lp.run_once(asyncio.Event()) == 10.0
    assert thresholds_reads(db) == 0


@pytest.mark.parametrize(("io", "delay"), [(None, 0.0), ("{not json", 10.0)])
async def test_a_full_engine_page_goes_again_at_once_only_when_a_vehicle_advanced(io, delay):
    lp = loop_named(built(Settings(worker_engine_batch=1), engine_db(io)), "engine")
    assert await lp.run_once(asyncio.Event()) == delay


async def test_vehicles_failing_every_pass_neither_starve_a_healthy_one_nor_keep_the_engine_loop_hot():
    broken = [{**r, "io": "{not json"} for r in rows_of(IMEI_1, journey())]
    rows = {IMEI_1: broken, IMEI_2: [{**r, "imei": IMEI_2} for r in broken], IMEI_3: rows_of(IMEI_3, journey())}
    queue = [work(V1, TENANT_A, IMEI_1), work(V2, TENANT_A, IMEI_2), work(V3, TENANT_A, IMEI_3)]

    def to_back(vehicle):
        queue.append(queue.pop(next(i for i, w in enumerate(queue) if w["vehicle_id"] == vehicle)))

    db, ops = engine_db(), Metrics("worker")
    db.script.update(
        {
            "trips.engine_work_list": lambda limit: queue[:limit],
            "telemetry.positions_since": lambda imei, after, limit: rows[imei][:limit],
            "trips.engine_attempt_failed": to_back,
        }
    )
    lp = loop_named(built(Settings(worker_engine_batch=2, worker_engine_concurrency=1), db, ops), "engine")

    delays = [await lp.run_once(asyncio.Event()) for _ in range(2)]

    assert delays == [10.0, 0.0], "a page of failures waits the interval; the next page reaches the healthy vehicle"
    assert [a[0] for fn, a in db.calls if fn == "trips.engine_attempt_failed"] == [V1, V2, V1]
    assert [a[0] for fn, a in db.calls if fn == "trips.engine_apply"] == [V3]
    assert sample(ops, "rada_worker_items_total", loop="engine", outcome="failed") == 3
    assert sample(ops, "rada_worker_items_total", loop="engine", outcome="applied") == 1


async def test_an_outage_after_the_list_is_read_backs_the_engine_loop_off_and_fails_no_vehicle():
    def down(*_):
        raise DbUnavailable("connection lost", detail={"sqlstate": "08006"})

    db, ops = engine_db(), Metrics("worker")
    db.script["trips.engine_state_get"] = down
    lp = loop_named(built(db=db, ops=ops), "engine")

    delay = await lp.run_once(asyncio.Event())

    assert 0.5 <= delay <= 1.0, "the first backoff, not the 10 s interval"
    assert sample(ops, "rada_worker_loop_failures_total", loop="engine") == 1
    assert sample(ops, "rada_worker_items_total", loop="engine", outcome="failed") == 0
    assert "trips.engine_attempt_failed" not in [fn for fn, _ in db.calls]


def test_every_engine_outcome_has_its_series_at_zero_from_start():
    ops = Metrics("worker")
    built(ops=ops)
    for outcome in ENGINE_OUTCOMES:
        assert sample(ops, "rada_worker_items_total", loop="engine", outcome=outcome) == 0


async def test_the_engine_reads_a_tenants_published_zones_and_an_empty_set_when_it_has_none():
    stage = {"id": str(uuid4()), "name": "Kencom", "lat": -1.28, "lon": 36.82, "radius_m": 80, "main": True}
    row = {"zone_set_id": uuid4(), "version": 3, "zones": json.dumps([stage]), "routes": "[]"}
    published = await engine_zones(FleetLookups(RecordingDb("rada_worker", {"fleet.zone_set_for_engine": [row]})))(
        TENANT_A
    )
    assert (published.version, published.locate(-1.28, 36.82).name) == (3, "Kencom")
    none = await engine_zones(FleetLookups(RecordingDb("rada_worker", {"fleet.zone_set_for_engine": []})))(TENANT_A)
    assert none.version == 0 and none.locate(-1.28, 36.82) is None


def test_the_default_worker_name_is_host_and_pid_in_the_claim_grammar():
    name = default_name()
    assert WORKER_NAME.fullmatch(name)
    assert name.endswith(f":{os.getpid()}")


def test_a_worker_name_outside_the_claim_grammar_is_refused_at_start_up():
    with pytest.raises(ValidationError):
        Settings(worker_name="worker 1")


@pytest.mark.parametrize(
    ("kw", "code"),
    [
        ({"worker_sender_batch": 5}, "sender_claim_exceeds_lease"),
        ({"worker_sender_batch": 8, "worker_sender_lease_seconds": 150}, None),
        ({"worker_sender_lease_seconds": 75}, "sender_lease_shorter_than_send"),
        ({"worker_step_timeout_seconds": 70}, "sender_pass_exceeds_step_timeout"),
        ({"worker_sms_reservation_stale_seconds": 120}, "sms_reservation_window_shorter_than_send"),
        ({"worker_step_timeout_seconds": 19}, "places_lookup_exceeds_step_timeout"),
        (
            {"worker_tracker_silent_minutes": 60, "worker_tracker_parked_minutes": 59},
            "tracker_parked_shorter_than_silent",
        ),
        ({"worker_tracker_silent_minutes": 60, "worker_tracker_parked_minutes": 60}, None),
        ({"worker_engine_vehicle_budget_seconds": 55}, None),
        ({"worker_engine_vehicle_budget_seconds": 56}, "engine_vehicle_budget_exceeds_step_timeout"),
        ({"db_worker_statement_timeout_ms": 62_000}, "engine_vehicle_budget_exceeds_step_timeout"),
        (
            {"worker_engine_vehicle_budget_seconds": 600, "worker_step_timeout_seconds": 844},
            "engine_vehicle_budget_exceeds_step_timeout",
        ),
        ({"worker_engine_vehicle_budget_seconds": 600, "worker_step_timeout_seconds": 844.5}, None),
    ],
)
def test_unsafe_worker_settings_are_refused_with_their_code_first(kw, code):
    s = Settings(**kw)
    if code is None:
        check(s)
        return
    with pytest.raises(ValueError, match=code) as refused:
        built(s)
    assert re.fullmatch(r"[a-z_]+(: .+)?", str(refused.value)), "env-check prints the code before the first colon"
    assert str(refused.value).split(":")[0] == code


def test_jobs_can_be_switched_off_by_name_and_an_unknown_name_stops_start_up(caplog):
    s = Settings(worker_jobs_off="telemetry.job_apply_retention, alerts.job_prune")
    assert s.worker_jobs_off == ["telemetry.job_apply_retention", "alerts.job_prune"]
    sup = built(s)
    assert "telemetry.job_apply_retention" not in sup.names and "alerts.job_prune" not in sup.names
    (line,) = records(caplog, "worker.jobs_off")
    assert line.jobs == ["alerts.job_prune", "telemetry.job_apply_retention"]
    with pytest.raises(ValueError, match=re.escape("worker_jobs_off_unknown: alerts.job_purne")):
        built(Settings(worker_jobs_off="alerts.job_purne"))


def test_the_sender_and_the_receipts_job_share_one_push_gateway():
    sup = built(Settings(push_gateway="fake", _env_file=None))
    sender = inspect.getclosurevars(sender_loop(sup).step).nonlocals["sender"]
    (runner,) = [p for p in sup.parts if p.name == "alerts.push_receipts"]
    assert isinstance(sender.push, FakePushGateway)
    assert runner.job.run.__self__._ask.__self__ is sender.push


async def test_the_expo_client_is_closed_with_the_worker():
    sup = built(Settings(push_gateway="expo", _env_file=None))
    (close,) = [c for c in sup.closers if isinstance(getattr(c, "__self__", None), ExpoPush)]
    await close()


def test_without_a_push_gateway_the_receipts_job_is_still_scheduled_and_can_be_switched_off():
    sup = built(Settings(push_gateway="none", _env_file=None))
    sender = inspect.getclosurevars(sender_loop(sup).step).nonlocals["sender"]
    assert sender.push is None
    assert "alerts.push_receipts" in sup.names
    off = built(Settings(push_gateway="none", worker_jobs_off="alerts.push_receipts", _env_file=None))
    assert "alerts.push_receipts" not in off.names


def test_the_sweeper_judges_only_the_inbox_sources_it_has_an_adapter_for():
    daraja = select_one(Settings(), "fake")
    assert inbox_sources({"daraja": daraja}) == {"daraja_c2b": daraja, "daraja_billing": daraja}
    assert inbox_sources({"fake": daraja}) == {}


def test_the_sender_counts_outcomes_skips_releases_and_faults():
    run = SendRun(5, False, {"sent": 3, "unknown": 1}, {"send_timeout": 1}, 1, 0, {"mark": 1})
    assert send_counts(run) == {"sent": 3, "unknown": 1, "skipped": 1, "released": 0, "fault_mark": 1}


def test_every_sender_outcome_has_its_series_at_zero_from_start_so_the_first_lost_claim_alerts():
    ops = Metrics("worker")
    compose(Settings(), RecordingDb("rada_worker"), ops, clock=FakeClock(AT), sources={})
    assert {"unknown", "fault_begin_send", "fault_mark", "fault_mark_lost", "fault_release"} <= set(SENDER_OUTCOMES)
    for outcome in SENDER_OUTCOMES:
        assert sample(ops, "rada_worker_items_total", loop="sender", outcome=outcome) == 0


def test_a_shutdown_grace_the_unit_would_cut_short_is_refused():
    assert Settings(worker_shutdown_seconds=10).worker_shutdown_seconds == 10
    with pytest.raises(ValidationError):
        Settings(worker_shutdown_seconds=11)
