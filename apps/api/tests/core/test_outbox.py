import asyncio
import json
from datetime import UTC, datetime

import asyncpg.exceptions as pg
import pytest

from rada.adapters.sms import SmsTemporary
from rada.core.errors import CODE_GRAMMAR, DbUnavailable, Invalid, error_code, error_from_pg
from rada.core.event_types import EVENT_TYPES
from rada.core.outbox import Event, Outbox, Parked, backlog, suspect
from rada.trips.events import TRIP_CLOSED
from tests.contract import RecordingDb, assert_matches_returns, published_event_types

AT = datetime(2026, 10, 23, 6, tzinfo=UTC)
CLOSED, PUBLISHED = "trips.trip_closed", "fleet.zone_set_published"


def row(i: int, type_: str = CLOSED) -> dict:
    return {"id": i, "aggregate": f"vehicle:{i}", "type": type_, "payload": json.dumps({"n": i}), "created_at": AT}


def outbox(handlers, *rows: dict, max_attempts: int = 5, max_suspect: int = 50) -> tuple[Outbox, RecordingDb]:
    db = RecordingDb("rada_worker", {"core.events_claim": list(rows)})
    return Outbox(db, "worker.trips", handlers, max_attempts=max_attempts, max_suspect=max_suspect), db


def test_events_match_the_published_shapes():
    assert_matches_returns(Event, "core.events_claim")


def test_every_type_a_consumer_can_subscribe_to_is_one_the_database_or_the_engine_publishes():
    assert published_event_types() >= {CLOSED, "install.job_activated", "alerts.raised"}
    assert published_event_types() >= EVENT_TYPES - {TRIP_CLOSED}
    assert TRIP_CLOSED in EVENT_TYPES


def test_a_misspelt_handler_fails_when_the_outbox_is_built_not_by_dropping_events():
    async def closed(e: Event) -> None: ...

    with pytest.raises(ValueError, match=r"unknown_event_type: trips\.trip_close\b"):
        Outbox(RecordingDb("rada_worker"), "worker.trips", {"trips.trip_close": closed})
    with pytest.raises(ValueError, match="no_handlers"):
        Outbox(RecordingDb("rada_worker"), "worker.trips", {})


async def test_each_event_goes_to_its_handler_in_order_and_the_cursor_moves_past_all():
    seen: list[int] = []

    async def closed(e: Event) -> None:
        seen.append(e.payload["n"])

    box, db = outbox({CLOSED: closed}, row(1), row(2, PUBLISHED), row(3))
    out = await box.drain_once()
    assert seen == [1, 3]
    assert (out.claimed, out.handled, out.skipped, out.acked_to, out.failed) == (3, 2, 1, 3, None)
    assert db.args_of("core.events_ack") == ("worker.trips", 3)


async def test_a_failing_handler_holds_the_cursor_before_its_event():
    async def boom(e: Event) -> None:
        if e.id == 2:
            raise RuntimeError("geocoder down")

    box, db = outbox({CLOSED: boom}, row(1), row(2), row(3))
    out = await box.drain_once()
    assert (out.handled, out.acked_to, out.failed.id, str(out.error), out.attempts) == (1, 1, 2, "geocoder down", 1)
    assert db.args_of("core.events_ack") == ("worker.trips", 1)


async def test_nothing_is_acked_when_the_first_event_fails_or_none_arrive():
    async def boom(e: Event) -> None:
        raise RuntimeError("down")

    box, db = outbox({CLOSED: boom}, row(5))
    assert (await box.drain_once()).acked_to is None
    empty, db2 = outbox({CLOSED: boom})
    assert (await empty.drain_once()).claimed == 0
    assert all(fn != "core.events_ack" for fn, _ in db.calls + db2.calls)


async def test_an_event_that_keeps_failing_is_reported_poisoned_and_a_success_clears_the_count():
    fail = {7}

    async def handler(e: Event) -> None:
        if e.id in fail:
            raise RuntimeError("end is null")

    box, db = outbox({CLOSED: handler}, row(7), max_attempts=3)
    runs = [await box.drain_once() for _ in range(3)]
    assert [(r.attempts, r.poisoned) for r in runs] == [(1, False), (2, False), (3, True)]
    assert [args for fn, args in db.calls if fn == "core.events_park"] == [("worker.trips", 7, 3, "runtime_error")]

    fail.clear()
    ok = await box.drain_once()
    assert (ok.handled, ok.attempts, ok.poisoned) == (1, 0, False)
    fail.add(7)
    assert (await box.drain_once()).attempts == 1


async def test_a_different_event_failing_starts_its_own_count():
    async def boom(e: Event) -> None:
        raise RuntimeError("down")

    db = RecordingDb("rada_worker", {"core.events_claim": [row(7)]})
    box = Outbox(db, "worker.trips", {CLOSED: boom}, max_attempts=3)
    await box.drain_once()
    await box.drain_once()
    db.script["core.events_claim"] = [row(8)]
    assert (await box.drain_once()).attempts == 1


async def test_backlog_is_this_consumers_row():
    db = RecordingDb(
        "rada_worker",
        {
            "core.events_backlog": [
                {"consumer": "worker.trips", "last_id": 9, "backlog": 2, "oldest_pending": AT, "parked": 0},
                {"consumer": "worker.alerts", "last_id": 3, "backlog": 0, "oldest_pending": None, "parked": 0},
            ]
        },
    )
    (mine,) = await Outbox(db, "worker.trips").backlog()
    assert (mine.last_id, mine.backlog) == (9, 2)


def test_parked_and_retried_events_match_the_published_shapes():
    assert_matches_returns(Parked, "core.events_parked_list")
    assert_matches_returns(Event, "core.events_claim_unparked")


async def test_register_states_its_start_and_every_park_call_names_this_consumer():
    db = RecordingDb("rada_worker")
    box = Outbox(db, "worker.trips")
    await box.register("head")
    await box.park(41, 5, "runtime_error")
    await box.unpark(41)
    await box.parked_done(41)
    await box.parked(10)
    assert db.calls == [
        ("core.events_register", ("worker.trips", "head")),
        ("core.events_park", ("worker.trips", 41, 5, "runtime_error")),
        ("core.events_unpark", ("worker.trips", 41)),
        ("core.events_parked_done", ("worker.trips", 41)),
        ("core.events_parked_list", ("worker.trips", 10)),
    ]


class GeocoderDown(Exception):
    pass


class Coded(Exception):
    def __init__(self, code: object):
        super().__init__("payload text that must not be stored")
        self.code = code


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (Invalid("trip 7 has no end", code="end_missing"), "end_missing"),
        (SmsTemporary("sms_timeout"), "sms_timeout"),
        (GeocoderDown("+254712345678 unreachable"), "geocoder_down"),
        (RuntimeError("x"), "runtime_error"),
        (Coded("Not A Code!"), "coded"),
        (Coded(None), "coded"),
    ],
)
def test_a_park_records_the_error_code_or_the_type_never_the_message(exc, code):
    assert error_code(exc) == code
    assert CODE_GRAMMAR.fullmatch(error_code(exc))


async def test_a_handler_that_hangs_counts_as_a_failure_so_it_can_be_parked():
    async def hang(e: Event) -> None:
        await asyncio.sleep(10)

    db = RecordingDb("rada_worker", {"core.events_claim": [row(7)]})
    box = Outbox(db, "worker.trips", {CLOSED: hang}, max_attempts=2, handler_timeout_s=0.01)
    first, second = await box.drain_once(), await box.drain_once()
    assert (first.attempts, isinstance(first.error, TimeoutError), second.poisoned) == (1, True, True)
    assert db.args_of("core.events_park") == ("worker.trips", 7, 2, "timeout_error")


def test_max_attempts_outside_what_the_park_accepts_fails_at_construction():
    for bad in (0, 1001):
        with pytest.raises(ValueError, match="max_attempts_invalid"):
            Outbox(RecordingDb("rada_worker"), "worker.trips", max_attempts=bad)


async def test_a_retry_pass_ends_handled_parks_and_parks_failures_again():
    async def handler(e: Event) -> None:
        if e.id == 8:
            raise Invalid("still broken", code="end_missing")

    db = RecordingDb("rada_worker", {"core.events_claim_unparked": [row(7), row(8), row(9, PUBLISHED)]})
    box = Outbox(db, "worker.trips", {CLOSED: handler}, max_attempts=4)
    out = await box.retry_parked()
    assert (out.claimed, out.done, out.parked_again) == (3, 2, 1)
    assert [(fn, args) for fn, args in db.calls if fn != "core.events_claim_unparked"] == [
        ("core.events_parked_done", ("worker.trips", 7)),
        ("core.events_park", ("worker.trips", 8, 4, "end_missing")),
        ("core.events_parked_done", ("worker.trips", 9)),
    ]


OUTAGES = (pg.ConnectionDoesNotExistError, pg.AdminShutdownError, pg.TooManyConnectionsError, pg.CannotConnectNowError)
SUSPECTS = (pg.DeadlockDetectedError, pg.SerializationError, pg.LockNotAvailableError, pg.QueryCanceledError)


def failing(*errors: BaseException):
    queue = list(errors)

    async def handler(e: Event) -> None:
        raise queue.pop(0)

    return handler


def slow() -> DbUnavailable:
    return DbUnavailable("QueryCanceledError", detail={"sqlstate": "57014"})


async def test_an_outage_counts_no_attempt_so_it_holds_the_stream_and_never_parks():
    errors: list[Exception] = [error_from_pg(cls("m")) for cls in OUTAGES[:3]] + [Invalid("x", code="bad")]

    async def handler(e: Event) -> None:
        raise errors.pop(0)

    box, db = outbox({CLOSED: handler}, row(7), max_attempts=2)
    runs = [await box.drain_once() for _ in range(3)]
    assert [(r.attempts, r.transient, r.poisoned, r.acked_to) for r in runs] == [(0, True, False, None)] * 3
    assert (await box.drain_once()).attempts == 1
    assert all(fn != "core.events_park" for fn, _ in db.calls)


@pytest.mark.parametrize("cls", SUSPECTS)
def test_the_database_answering_about_the_statement_is_suspect_and_a_lost_connection_is_not(cls):
    assert suspect(error_from_pg(cls("m")))
    assert suspect(slow())
    assert not any(suspect(error_from_pg(o("m"))) for o in OUTAGES)
    assert not suspect(SmsTemporary("sms_timeout"))
    assert not suspect(DbUnavailable("TimeoutError"))


async def test_a_slow_event_parks_after_max_suspect_failures_in_a_row_instead_of_holding_the_stream():
    box, db = outbox({CLOSED: failing(slow(), slow(), slow())}, row(7), max_suspect=3)
    runs = [await box.drain_once() for _ in range(3)]
    seen = [(r.suspect, r.transient, r.poisoned) for r in runs]
    assert seen == [(1, True, False), (2, True, False), (3, False, True)]
    assert db.args_of("core.events_park") == ("worker.trips", 7, 3, "db_unavailable")


async def test_an_outage_between_suspect_failures_neither_counts_nor_resets_them():
    outage = error_from_pg(pg.ConnectionDoesNotExistError("m"))
    box, db = outbox({CLOSED: failing(slow(), outage, outage, slow())}, row(7), max_suspect=2)
    runs = [await box.drain_once() for _ in range(4)]
    assert [(r.suspect, r.poisoned) for r in runs] == [(1, False), (1, False), (1, False), (2, True)]
    assert db.args_of("core.events_park")[2] == 2


async def test_suspect_failures_and_attempts_are_counted_apart_and_a_park_records_both():
    box, db = outbox({CLOSED: failing(Invalid("x", code="bad"), slow(), slow())}, row(7), max_suspect=2)
    runs = [await box.drain_once() for _ in range(3)]
    assert [(r.attempts, r.suspect, r.poisoned) for r in runs] == [(1, 0, False), (1, 1, False), (1, 2, True)]
    assert db.args_of("core.events_park") == ("worker.trips", 7, 3, "db_unavailable")


async def test_another_event_at_the_head_starts_its_own_suspect_count():
    db = RecordingDb("rada_worker", {"core.events_claim": [row(7)]})
    box = Outbox(db, "worker.trips", {CLOSED: failing(slow(), slow(), slow())}, max_suspect=2)
    assert (await box.drain_once()).suspect == 1
    db.script["core.events_claim"] = [row(8)]
    assert ((r := await box.drain_once()).suspect, r.poisoned) == (1, False)


@pytest.mark.parametrize("bad", [0, 1001])
def test_max_suspect_is_held_to_what_a_park_can_record(bad):
    with pytest.raises(ValueError, match="max_suspect_invalid"):
        Outbox(RecordingDb("rada_worker"), "worker.trips", max_suspect=bad)


async def test_a_retry_pass_parks_a_suspect_event_again_and_goes_on_with_the_rest():
    async def handler(e: Event) -> None:
        if e.id == 7:
            raise error_from_pg(pg.LockNotAvailableError("m"))

    db = RecordingDb("rada_worker", {"core.events_claim_unparked": [row(7), row(8)]})
    out = await Outbox(db, "worker.trips", {CLOSED: handler}).retry_parked()
    assert (out.claimed, out.done, out.parked_again, out.kept) == (2, 1, 1, 0)
    assert db.args_of("core.events_park") == ("worker.trips", 7, 5, "db_busy")


async def test_a_stop_ends_the_batch_before_the_next_event_and_acks_what_was_handled():
    stop = asyncio.Event()
    seen: list[int] = []

    async def handler(e: Event) -> None:
        seen.append(e.id)
        stop.set()

    box, db = outbox({CLOSED: handler}, row(7), row(8), row(9))
    out = await box.drain_once(stop=stop)
    assert (seen, out.claimed, out.handled, out.acked_to, out.failed) == ([7], 3, 1, 7, None)
    assert db.args_of("core.events_ack") == ("worker.trips", 7)


async def test_a_caller_names_what_counts_as_transient():
    async def handler(e: Event) -> None:
        raise SmsTemporary("sms_timeout")

    db = RecordingDb("rada_worker", {"core.events_claim": [row(7)]})
    box = Outbox(db, "worker.trips", {CLOSED: handler}, transient=lambda e: isinstance(e, SmsTemporary))
    assert (await box.drain_once()).transient
    assert not (await outbox({CLOSED: handler}, row(7))[0].drain_once()).transient


async def test_a_retry_pass_stops_at_an_outage_and_leaves_the_rest_for_the_next_pass():
    async def handler(e: Event) -> None:
        if e.id == 8:
            raise DbUnavailable("down")

    db = RecordingDb("rada_worker", {"core.events_claim_unparked": [row(7), row(8), row(9)]})
    out = await Outbox(db, "worker.trips", {CLOSED: handler}).retry_parked()
    assert (out.claimed, out.done, out.parked_again, out.kept) == (3, 1, 0, 2)
    assert [(fn, args) for fn, args in db.calls if fn != "core.events_claim_unparked"] == [
        ("core.events_parked_done", ("worker.trips", 7))
    ]


async def test_the_backlog_of_every_consumer_comes_from_one_call():
    rows = [
        {"consumer": "worker.trips", "last_id": 9, "backlog": 2, "oldest_pending": AT, "parked": 0},
        {"consumer": "worker.alerts", "last_id": 3, "backlog": 0, "oldest_pending": None, "parked": 0},
    ]
    got = await backlog(RecordingDb("rada_worker", {"core.events_backlog": rows}))
    assert [(b.consumer, b.backlog) for b in got] == [("worker.trips", 2), ("worker.alerts", 0)]
