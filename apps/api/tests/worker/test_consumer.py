import asyncio
import json
from datetime import UTC, datetime

import pytest

from rada.adapters.clock import FakeClock
from rada.core.errors import DbUnavailable, Invalid
from rada.core.outbox import Event, Outbox
from rada.worker.consumer import Consumer, ConsumerRun, consumer_counts
from tests.contract import RecordingDb
from tests.worker.support import AT, PHONE, metrics, records, sample

CLOSED = "trips.trip_closed"


def row(i: int) -> dict:
    return {
        "id": i,
        "aggregate": f"vehicle:{i}",
        "type": CLOSED,
        "payload": "{}",
        "created_at": datetime(2026, 10, 23, tzinfo=UTC),
    }


def consumer(handler, *rows: dict, max_suspect: int = 50):
    db = RecordingDb("rada_worker", {"core.events_claim": list(rows), "core.events_claim_unparked": []})
    ops, wm = metrics()
    clock = FakeClock(AT)
    box = Outbox(db, "worker.test", {CLOSED: handler}, max_attempts=2, max_suspect=max_suspect)
    return Consumer(box, batch=3, clock=clock, metrics=wm), db, ops, clock


async def fine(e: Event) -> None: ...


def called(db: RecordingDb) -> list[str]:
    return [fn.removeprefix("core.events_") for fn, _ in db.calls]


async def test_it_registers_at_the_head_once_before_its_first_claim_and_retries_released_events_each_minute():
    c, db, _, clock = consumer(fine, row(1))
    stop = asyncio.Event()
    await c.step(stop)
    await c.step(stop)
    clock.advance(60)
    await c.step(stop)
    assert called(db) == [
        "register",
        "claim",
        "ack",
        "claim_unparked",
        "claim",
        "ack",
        "claim",
        "ack",
        "claim_unparked",
    ]
    assert db.args_of("core.events_register") == ("worker.test", "head")
    assert c.name == "outbox:worker.test"


async def test_a_full_batch_says_more_and_a_short_one_does_not():
    full, *_ = consumer(fine, row(1), row(2), row(3))
    short, *_ = consumer(fine, row(1))
    assert (await full.step(asyncio.Event())).more
    assert not (await short.step(asyncio.Event())).more


async def test_a_poison_event_is_parked_logged_at_error_and_counted(caplog):
    async def broken(e: Event) -> None:
        raise Invalid(f"no end for {PHONE}", code="end_missing")

    c, db, ops, _ = consumer(broken, row(7))
    first = await c.step(asyncio.Event())
    second = await c.step(asyncio.Event())
    assert (first.parked, second.parked, second.more) == (0, 1, False)
    assert db.args_of("core.events_park") == ("worker.test", 7, 2, "end_missing")
    (warn,) = records(caplog, "outbox.handler_failed")
    (err,) = records(caplog, "outbox.poisoned")
    assert (err.levelname, err.consumer, err.event_id, err.type, err.attempts, err.error) == (
        "ERROR",
        "worker.test",
        7,
        CLOSED,
        2,
        "end_missing",
    )
    assert warn.attempts == 1
    assert PHONE not in json.dumps([vars(warn), vars(err)], default=str)
    assert sample(ops, "rada_worker_outbox_parked_total", consumer="worker.test") == 1


async def test_an_outage_in_a_handler_is_raised_for_the_loop_to_back_off_and_parks_nothing():
    async def down(e: Event) -> None:
        if e.id == 2:
            raise DbUnavailable("down")

    c, db, _, _ = consumer(down, row(1), row(2), row(3))
    for _ in range(3):
        with pytest.raises(DbUnavailable):
            await c.step(asyncio.Event())
    assert db.args_of("core.events_ack") == ("worker.test", 1)
    assert "park" not in called(db)


async def test_a_slow_event_is_raised_for_backoff_until_its_suspect_bound_then_parked_and_alerted(caplog):
    async def slow(e: Event) -> None:
        raise DbUnavailable("QueryCanceledError", detail={"sqlstate": "57014"})

    c, db, ops, _ = consumer(slow, row(7), max_suspect=3)
    for _ in range(2):
        with pytest.raises(DbUnavailable):
            await c.step(asyncio.Event())
    assert (await c.step(asyncio.Event())).parked == 1
    assert db.args_of("core.events_park") == ("worker.test", 7, 3, "db_unavailable")
    (err,) = records(caplog, "outbox.poisoned")
    assert (err.attempts, err.suspect, err.error) == (0, 3, "db_unavailable")
    assert sample(ops, "rada_worker_outbox_parked_total", consumer="worker.test") == 1


async def test_a_stop_mid_batch_acks_the_events_already_handled():
    stop = asyncio.Event()

    async def stopping(e: Event) -> None:
        stop.set()

    c, db, *_ = consumer(stopping, row(1), row(2), row(3))
    assert (await c.step(stop)).handled == 1
    assert db.args_of("core.events_ack") == ("worker.test", 1)


async def test_no_retry_pass_starts_once_stop_is_set():
    c, db, _, _ = consumer(fine, row(1))
    stop = asyncio.Event()
    stop.set()
    await c.step(stop)
    assert "claim_unparked" not in called(db)


def test_its_counts_by_outcome():
    run = ConsumerRun(claimed=5, handled=3, skipped=1, parked=1, retried=2, parked_again=0, more=False)
    assert consumer_counts(run) == {"handled": 3, "skipped": 1, "parked": 1, "retried": 2, "parked_again": 0}


@pytest.mark.parametrize("kw", [{"batch": 0}, {"retry_every": 0}])
def test_impossible_consumer_settings_fail_when_built(kw):
    _, wm = metrics()
    box = Outbox(RecordingDb("rada_worker"), "worker.test", {CLOSED: fine})
    with pytest.raises(ValueError, match="consumer_invalid"):
        Consumer(box, clock=FakeClock(AT), metrics=wm, **{"batch": 10, **kw})
