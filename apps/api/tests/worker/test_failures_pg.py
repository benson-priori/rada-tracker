"""Failure tests on the real procedures, one fault at a time (ADR-0034 section 6). Every fault is injected on
localhost, into this run's own database: through a relay in front of Postgres that can go silent or go down, or
through a provider that hangs or loses its answer. The blast radius is the test's own pool, consumer, tenant and
notices, and every relay is restored in `finally`.

One hypothesis per test:
- a dependency down for longer than `max_attempts` passes parks nothing, and the event is handled once it is back;
- the database going away mid-batch loses nothing: the batch not acked is delivered again;
- a silent network fails a job soon after the role's limit, as transient, and the next run succeeds;
- a poison event is parked, alerted and counted, the stream goes on past it, and once released it is handled;
- a send past its deadline, or one whose answer was lost, ends `unknown` and is never sent again;
- a stop mid-batch loses no event and sends no notice twice;
- two workers at once send each notice once, and handle each event at least once and at most once each."""

import asyncio
import logging
import random
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from uuid import uuid4

import pytest

from rada.adapters.clock import FakeClock
from rada.adapters.sms.fake import FakeSmsGateway
from rada.adapters.sms.port import SmsIndeterminate, SmsResult
from rada.alerts.models import Notification
from rada.alerts.notices import Notices
from rada.alerts.store import AlertsStore
from rada.core.db import Db
from rada.core.errors import DbUnavailable, Invalid
from rada.core.outbox import Event, Handler, Outbox
from rada.core.settings import Settings
from rada.ops.metrics import Metrics
from rada.worker import Supervisor, compose
from rada.worker.consumer import CONSUMER_OUTCOMES, Consumer, consumer_counts
from rada.worker.jobs import export_backlog
from rada.worker.loop import Loop
from rada.worker.metrics import WorkerMetrics
from rada.worker.scheduler import JobRunner
from tests.alerts.test_sender import metered, raise_alerts
from tests.conftest import TEST_DB, _dsn_for
from tests.core.test_db_stall_pg import Relay
from tests.events import DEADLINE_S, PAUSE_S
from tests.worker.support import AT, metrics, records, sample

TYPE = "install.job_activated"


class Outage(Relay):
    """The stall relay, which can also go down: every open connection is cut, and a new one is closed on arrival."""

    def __init__(self, host: str, port: int):
        super().__init__(host, port)
        self.down = False

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.down:
            writer.close()
            return
        await super()._client(reader, writer)

    def cut(self) -> None:
        self.down = True
        for task in list(self.tasks):
            task.cancel()

    def restore(self) -> None:
        self.down = self.silent = False


class Provider(FakeSmsGateway):
    """The fake provider, counting each send by key. A key in `hang` waits past any deadline; a key in `lost` is
    taken and its answer lost."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: Counter[str] = Counter()
        self.hang: set[str] = set()
        self.lost: set[str] = set()
        self.entered = asyncio.Event()

    async def send(self, to_e164: str, body: str, idempotency_key: str) -> SmsResult:
        self.calls[idempotency_key] += 1
        if idempotency_key in self.hang:
            self.entered.set()
            await asyncio.Event().wait()
        result = await super().send(to_e164, body, idempotency_key)
        if idempotency_key in self.lost:
            raise SmsIndeterminate("response_lost")
        return result


@pytest.fixture
async def relay(db_ready):
    host, port = _dsn_for("rada_worker", db_ready).split("@")[1].split("/")[0].rsplit(":", 1)
    r = Outage(host, int(port))
    listen = await r.start()
    db = await Db.connect(
        f"postgresql://rada_worker@127.0.0.1:{listen}/{TEST_DB}", min_size=1, max_size=2, statement_timeout_ms=500
    )
    try:
        yield r, db
    finally:
        r.restore()
        db.pool.terminate()
        await r.close()


@pytest.fixture
async def appender(db_ready):
    db = await Db.connect(_dsn_for("postgres", db_ready), min_size=1, max_size=1)
    try:
        yield db
    finally:
        await db.close()


async def append(db: Db, aggregate: str, n: int = 1) -> list[int]:
    return [await db.call_value("core.events_append", aggregate, TYPE) for _ in range(n)]


def aggregate() -> str:
    return f"chaos:{uuid4().hex[:8]}"


async def consumer_loop(
    db: Db,
    handler: Handler,
    *,
    consumer: str | None = None,
    max_attempts: int = 5,
    batch: int = 100,
    clock: FakeClock | None = None,
) -> tuple[Outbox, Loop, Metrics, WorkerMetrics]:
    """A test consumer that starts at the end of the stream, so it meets only what is appended after."""
    ops, wm = metrics()
    clock = clock or FakeClock(AT)
    box = Outbox(db, consumer or f"test.chaos.{uuid4().hex[:8]}", {TYPE: handler}, max_attempts=max_attempts)
    await box.register("tail")
    step = Consumer(box, batch=batch, clock=clock, metrics=wm)
    lp = Loop(
        step.name,
        step.step,
        interval=2,
        timeout=30,
        clock=clock,
        metrics=wm,
        rng=random.Random(0),
        report=consumer_counts,
        outcomes=CONSUMER_OUTCOMES,
    )
    return box, lp, ops, wm


async def until(done: Callable[[], bool], step: Callable[[], Awaitable[object]]) -> None:
    """`step` until `done()`, within the outbox deadline: a claim waits for every older writer on the cluster."""
    deadline = time.monotonic() + DEADLINE_S
    while not done():
        assert time.monotonic() < deadline, "the worker did not get there in time"
        await step()
        await asyncio.sleep(PAUSE_S)


def passes(lp: Loop) -> Callable[[], Awaitable[float]]:
    return lambda: lp.run_once(asyncio.Event())


def part(sup: Supervisor, name: str) -> Loop | JobRunner:
    (found,) = [p for p in sup.parts if p.name == name]
    assert isinstance(found, Loop | JobRunner)
    return found


def worker(db: Db, provider: Provider, ops: Metrics | None = None, **kw: object) -> Supervisor:
    s = Settings(worker_name=f"chaos-{uuid4().hex[:8]}", **kw)
    return compose(s, db, ops or Metrics("worker"), clock=FakeClock(AT), gateway=metered(provider, db), sources={})


async def one_notice(api_db: Db, worker_db: Db) -> tuple[Callable[[], Awaitable[Notification]], str]:
    owner, tenant, _ = await raise_alerts(api_db, Notices(worker_db), 1)
    store = AlertsStore(api_db)

    async def current() -> Notification:
        (n,) = await store.notifications_list(owner, tenant)
        return n

    return current, f"ntf:{(await current()).id}"


def loop_failures(caplog: pytest.LogCaptureFixture, loop: str) -> set[tuple[str, bool]]:
    return {(r.error, r.transient) for r in records(caplog, "worker.loop.failed") if r.loop == loop}


async def test_a_dependency_down_for_longer_than_max_attempts_parks_nothing_and_the_event_is_handled_when_back(
    appender, worker_db, relay, caplog
):
    r, dependency = relay
    mine, seen = aggregate(), []

    async def handler(e: Event) -> None:
        if e.aggregate == mine:
            await dependency.call("core.events_backlog")
            seen.append(e.id)

    box, lp, ops, _ = await consumer_loop(worker_db, handler, max_attempts=2)
    r.cut()
    (event,) = await append(appender, mine)
    await until(lambda: lp.failures >= 5, passes(lp))
    assert (seen, await box.parked()) == ([], [])
    assert loop_failures(caplog, lp.name) == {("db_unavailable", True)}

    r.restore()
    await until(lambda: seen == [event], passes(lp))
    assert (await box.parked(), [b.parked for b in await box.backlog()]) == ([], [0])
    assert sample(ops, "rada_worker_outbox_parked_total", consumer=box.consumer) == 0
    assert sample(ops, "rada_worker_items_total", loop=lp.name, outcome="handled") >= 1


async def test_the_database_going_away_mid_batch_loses_nothing_and_the_batch_not_acked_comes_again(
    appender, relay, caplog
):
    r, db = relay
    mine, seen = aggregate(), []

    async def handler(e: Event) -> None:
        if e.aggregate == mine:
            seen.append(e.id)
            if len(seen) == 1:
                r.cut()

    box, lp, _, _ = await consumer_loop(db, handler)
    ids = await append(appender, mine, 3)
    await until(lambda: lp.failures >= 3, passes(lp))
    assert loop_failures(caplog, lp.name) == {("db_unavailable", True)}

    r.restore()
    await until(lambda: set(ids) <= set(seen[1:]), passes(lp))
    assert seen.count(ids[0]) == 2, "handled, not acked, so delivered again"
    assert not set(ids) & {e.id for e in await box.claim(1000)}
    assert await box.parked() == []


async def test_a_silent_network_fails_a_job_soon_after_the_role_limit_as_transient_and_the_next_run_succeeds(
    relay, caplog
):
    caplog.set_level(logging.INFO, "rada.worker.scheduler")
    r, db = relay
    ops = Metrics("worker")
    runner = part(compose(Settings(), db, ops, clock=FakeClock(AT), sources={}), "core.outbox_backlog")
    assert isinstance(runner, JobRunner)
    r.silent = True
    started = time.monotonic()
    assert isinstance(await runner.run_once(asyncio.Event()), DbUnavailable)
    assert time.monotonic() - started < 4

    r.silent = False
    assert await runner.run_once(asyncio.Event()) is None
    lines = [x for x in records(caplog, "worker.job") if x.job == "core.outbox_backlog"]
    assert [(x.result, getattr(x, "transient", None)) for x in lines] == [("fail", True), ("ok", None)]
    for result in ("ok", "fail"):
        assert sample(ops, "rada_job_runs_total", job="core.outbox_backlog", result=result) == 1
    assert sample(ops, "rada_job_last_success_timestamp_seconds", job="core.outbox_backlog") == AT.timestamp()


async def test_a_poison_event_is_parked_alerted_and_counted_the_stream_goes_on_and_once_released_it_is_handled(
    appender, worker_db, caplog
):
    mine, seen, fixed = aggregate(), [], asyncio.Event()

    async def handler(e: Event) -> None:
        if e.aggregate != mine:
            return
        if e.id == bad and not fixed.is_set():
            raise Invalid(code="payload_invalid")
        seen.append(e.id)

    clock = FakeClock(AT)
    box, lp, ops, wm = await consumer_loop(worker_db, handler, max_attempts=3, clock=clock)
    bad, good = await append(appender, mine, 2)
    await until(lambda: seen == [good], passes(lp))
    (line,) = records(caplog, "outbox.poisoned")
    assert (line.event_id, line.attempts, line.error, line.levelname) == (bad, 3, "payload_invalid", "ERROR")
    assert [(p.event_id, p.state, p.attempts, p.error) for p in await box.parked()] == [
        (bad, "parked", 3, "payload_invalid")
    ]
    assert sample(ops, "rada_worker_outbox_parked_total", consumer=box.consumer) == 1
    await export_backlog(worker_db, wm, clock)
    assert sample(ops, "rada_outbox_parked_events", consumer=box.consumer) == 1

    await box.unpark(bad)
    fixed.set()
    clock.advance(61)
    await until(lambda: seen == [good, bad], passes(lp))
    assert (await box.parked(), [b.parked for b in await box.backlog()]) == ([], [0])
    assert sample(ops, "rada_worker_items_total", loop=lp.name, outcome="retried") == 1


@pytest.mark.parametrize(("fault", "error"), [("hang", "send_timeout"), ("lost", "response_lost")])
async def test_a_send_past_its_deadline_or_whose_answer_was_lost_ends_unknown_and_is_never_sent_again(
    fault, error, api_db, worker_db
):
    current, key = await one_notice(api_db, worker_db)
    provider = Provider()
    getattr(provider, fault).add(key)
    ops = Metrics("worker")
    sup = worker(worker_db, provider, ops, worker_sender_deadline_seconds=0.5)
    sender = part(sup, "sender")
    await until(lambda: provider.calls[key] == 1, passes(sender))
    n = await current()
    assert (n.status, n.attempts, n.last_error) == ("unknown", 1, error)

    for _ in range(2):
        await sender.run_once(asyncio.Event())
    assert await part(sup, "alerts.job_notifications_sweep").run_once(asyncio.Event()) is None
    assert ((await current()).status, provider.calls[key], provider.resends_after_indeterminate) == ("unknown", 1, 0)
    assert sample(ops, "rada_worker_items_total", loop="sender", outcome="unknown") >= 1


async def test_a_stop_mid_batch_loses_no_event_and_sends_no_notice_twice(appender, api_db, worker_db, caplog):
    caplog.set_level(logging.INFO, "rada.worker.supervisor")
    current, key = await one_notice(api_db, worker_db)
    provider = Provider()
    provider.hang.add(key)
    sender = part(worker(worker_db, provider, worker_sender_deadline_seconds=60), "sender")
    mine, handling = aggregate(), asyncio.Event()

    async def handler(e: Event) -> None:
        if e.aggregate == mine:
            handling.set()
            await asyncio.Event().wait()

    box, consumer, _, _ = await consumer_loop(worker_db, handler)
    (event,) = await append(appender, mine)
    _, wm = metrics()
    sup = Supervisor([sender, consumer], wm)
    stop = asyncio.Event()
    sup.start(stop)
    await asyncio.wait_for(asyncio.gather(handling.wait(), provider.entered.wait()), DEADLINE_S)
    stop.set()
    assert await sup.stop(grace=0.2) is False
    (line,) = records(caplog, "worker.stopped")
    assert line.cancelled == sorted([consumer.name, "sender"])

    assert event in {e.id for e in await Outbox(worker_db, box.consumer).claim(1000)}, "never acked: comes again"
    in_flight = (await current()).status
    other = Provider()
    await part(worker(worker_db, other), "sender").run_once(asyncio.Event())
    assert ((await current()).status, provider.calls[key], other.calls[key]) == (in_flight, 1, 0)
    assert in_flight not in ("queued", "sent")


async def test_two_workers_at_once_send_each_notice_once(api_db, worker_db):
    owner, tenant, _ = await raise_alerts(api_db, Notices(worker_db), 6)
    notices = await AlertsStore(api_db).notifications_list(owner, tenant)
    mine = {f"ntf:{n.id}" for n in notices}
    providers = [Provider(), Provider()]
    senders = [part(worker(worker_db, p), "sender") for p in providers]

    def calls() -> Counter[str]:
        return Counter({k: sum(p.calls[k] for p in providers) for k in mine})

    await until(lambda: all(calls().values()), lambda: asyncio.gather(*(s.run_once(asyncio.Event()) for s in senders)))
    assert set(calls().values()) == {1}
    assert {n.status for n in await AlertsStore(api_db).notifications_list(owner, tenant)} == {"sent"}


async def test_two_workers_on_one_consumer_handle_each_event_at_least_once_and_at_most_once_each(appender, worker_db):
    mine, seen = aggregate(), Counter()

    async def handler(e: Event) -> None:
        if e.aggregate == mine:
            await asyncio.sleep(0.005)
            seen[e.id] += 1

    box, first, _, _ = await consumer_loop(worker_db, handler, batch=5)
    _, second, _, _ = await consumer_loop(worker_db, handler, consumer=box.consumer, batch=5)
    ids = await append(appender, mine, 20)
    stop = asyncio.Event()
    await until(lambda: set(ids) <= set(seen), lambda: asyncio.gather(first.run_once(stop), second.run_once(stop)))
    assert max(seen.values()) <= 2, "a batch both claimed before either acked is handled by each, never more"
    assert not set(ids) & {e.id for e in await box.claim(1000)}
    assert await box.parked() == []
