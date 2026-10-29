"""The outbox against the real `core.events`: an event whose transaction commits after a later event was claimed
and acked must still be delivered. Identity values are taken before commit, so a cursor on `id` alone can move
past an id that is still in flight."""

import asyncio
import time
from uuid import uuid4

import asyncpg
import pytest

from rada.core.errors import Invalid, NotFound
from rada.core.outbox import Drained, Event, Outbox
from tests.conftest import _dsn_for
from tests.events import DEADLINE_S, PAUSE_S, drain, drain_until


async def test_an_event_committed_late_is_not_skipped(db_ready, worker_db):
    box = Outbox(worker_db, f"test.gap.{uuid4().hex[:8]}")
    await drain(box)
    slow = await asyncpg.connect(_dsn_for("postgres", db_ready))
    fast = await asyncpg.connect(_dsn_for("postgres", db_ready))
    try:
        tx = slow.transaction()
        await tx.start()
        early = await slow.fetchval("select core.events_append('test:slow', 'test.gap', '{}')")
        late = await fast.fetchval("select core.events_append('test:fast', 'test.gap', '{}')")
        assert early < late
        seen = await drain(box)
        await tx.commit()
        seen += await drain_until(box, {early, late} - set(seen))
    finally:
        await slow.close()
        await fast.close()
    assert early in seen and late in seen


async def test_an_event_written_after_a_restore_into_a_new_cluster_is_delivered(db_ready, worker_db):
    """A dump keeps each cursor's xid from the old cluster, while a new cluster counts its xids from the start, so an
    event written after the restore sorts behind the cursor. Simulated with a cursor ahead of this cluster's xids."""
    consumer = f"test.restored.{uuid4().hex[:8]}"
    box = Outbox(worker_db, consumer)
    admin = await asyncpg.connect(_dsn_for("postgres", db_ready))
    try:
        await admin.execute(
            "insert into core.event_cursors(consumer, last_xid, last_id) select $1,"
            " (pg_current_xact_id()::text::bigint + 1000000)::text::xid8, coalesce(max(id), 0) from core.events",
            consumer,
        )
        fresh = await admin.fetchval("select core.events_append('test:restored', 'test.restored', '{}')")
        seen = await drain_until(box, {fresh})
        (mine,) = await box.backlog()
    finally:
        await admin.execute("delete from core.event_cursors where consumer = $1", consumer)
        await admin.close()
    assert (fresh in seen, mine.backlog) == (True, 0)


async def test_a_claim_while_another_transaction_holds_the_cursor_returns_nothing_at_once(db_ready, worker_db):
    """DB-13, which pgTAP cannot show in one session: one claimer per consumer, and a second claimer is not made to
    wait up to the worker's 60 s statement limit. The lock is held for well under a second, because any open
    transaction holds the cluster-wide outbox horizon for every other session's tests (ADR-0032)."""
    consumer = f"test.locked.{uuid4().hex[:8]}"
    box = Outbox(worker_db, consumer)
    await box.register("head")
    admin = await asyncpg.connect(_dsn_for("postgres", db_ready))
    try:
        mine = await admin.fetchval("select core.events_append('test:locked', 'test.locked', '{}')")
        assert mine in await pending_ids(box, {mine}), "the event is deliverable before the cursor is locked"
        tx = admin.transaction()
        await tx.start()
        try:
            await admin.execute("select 1 from core.event_cursors where consumer = $1 for update", consumer)
            t0 = time.monotonic()
            locked = await box.claim(1000)
            claim_s = time.monotonic() - t0
            t0 = time.monotonic()
            await box.register("head")
            register_s = time.monotonic() - t0
        finally:
            await tx.rollback()
        after = await box.claim(1000)
    finally:
        await admin.close()
    assert (locked, claim_s < 1.0, register_s < 1.0) == ([], True, True)
    assert mine in {e.id for e in after}, "released, the same claim delivers again"


async def test_a_poison_event_is_parked_then_released_and_retried(db_ready, worker_db):
    consumer = f"test.poison.{uuid4().hex[:8]}"
    admin = await asyncpg.connect(_dsn_for("postgres", db_ready))
    try:
        bad = await admin.fetchval("select core.events_append($1, 'alerts.raised', '{}')", f"test:{consumer}")
    finally:
        await admin.close()
    broken = {bad}

    async def handler(e: Event) -> None:
        if e.id in broken:
            raise Invalid("cannot handle", code="end_missing")

    box = Outbox(worker_db, consumer, {"alerts.raised": handler}, max_attempts=2)
    await box.register("head")
    parked_run = await drain_until_poisoned(box, bad)
    assert (parked_run.failed.id, parked_run.attempts) == (bad, 2)
    [p] = await box.parked()
    assert (p.event_id, p.attempts, p.error, p.state, p.type) == (bad, 2, "end_missing", "parked", "alerts.raised")
    assert bad not in await pending_ids(box, set()), "the stream went on past the parked event"
    assert [b.parked for b in await box.backlog()] == [1]

    await box.unpark(bad)
    assert [b.parked for b in await box.backlog()] == [0], "an event released to retry is no longer counted parked"
    broken.clear()
    retried = await box.retry_parked()
    assert (retried.claimed, retried.done, retried.parked_again) == (1, 1, 0)
    assert await box.parked() == []


async def test_a_consumer_that_never_registered_is_refused_rather_than_registered_at_the_tail(db_ready, worker_db):
    async def handler(e: Event) -> None: ...

    box = Outbox(worker_db, f"test.unregistered.{uuid4().hex[:8]}", {"alerts.raised": handler})
    for call in (lambda: box.claim(10), lambda: box.ack(1), lambda: box.parked_done(1), box.drain_once):
        with pytest.raises(NotFound) as refused:
            await call()
        assert refused.value.code == "consumer_unknown"
    assert await box.backlog() == []
    await box.register("head")
    assert isinstance(await box.claim(10), list)


async def pending_ids(box: Outbox, want: set[int]) -> set[int]:
    """The ids a claim delivers now, without acking, polling until `want` arrives (ADR-0032 horizon)."""
    deadline = time.monotonic() + DEADLINE_S
    while True:
        seen = {e.id for e in await box.claim(1000)}
        if want <= seen or time.monotonic() > deadline:
            return seen
        await asyncio.sleep(PAUSE_S)


async def drain_until_poisoned(box: Outbox, event_id: int) -> Drained:
    deadline = time.monotonic() + DEADLINE_S
    while time.monotonic() < deadline:
        out = await box.drain_once(1000)
        if out.poisoned and out.failed is not None and out.failed.id == event_id:
            return out
        if out.claimed == 0:
            await asyncio.sleep(PAUSE_S)
    raise AssertionError(f"event {event_id} was not parked within {DEADLINE_S}s")
