import asyncio
import json
import logging
import re
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from rada.adapters import closing
from rada.core.settings import Settings
from rada.ops import processes
from rada.ops.metrics import Metrics
from rada.worker import NotAlive, PartEnded
from tests.ops.test_listener_process import FakeDb, get

UNIT = Path(__file__).resolve().parents[4] / "deploy" / "systemd" / "rada-worker.service"


class Db(FakeDb):
    def __init__(self, up: bool = True, close_hangs: bool = False):
        super().__init__(up)
        self.close_hangs = close_hangs
        self.closed = False

    async def close(self):
        if self.close_hangs:
            await asyncio.Event().wait()
        self.closed = True


class FakeSupervisor:
    names = ["sender", "outbox:alerts"]

    def __init__(self, dead: tuple[str, ...] = ()):
        self.dead = set(dead)
        self.ran = asyncio.Event()
        self.ends = asyncio.Event()
        self.stopped_with: float | None = None
        self.closed = False

    def healthy(self) -> bool:
        return not self.dead

    async def check(self) -> None:
        if self.dead:
            raise NotAlive(", ".join(sorted(self.dead)))

    async def run_until(self, stop: asyncio.Event) -> None:
        self.ran.set()
        ended = asyncio.ensure_future(self.ends.wait())
        stopped = asyncio.ensure_future(stop.wait())
        await asyncio.wait({ended, stopped}, return_when=asyncio.FIRST_COMPLETED)
        ended.cancel()
        stopped.cancel()
        if self.ends.is_set():
            raise PartEnded("worker_part_ended: sender")

    async def stop(self, grace: float) -> bool:
        self.stopped_with = grace
        return True

    async def close(self) -> None:
        self.closed = True


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def wired(monkeypatch):
    w = SimpleNamespace(db=Db(), sup=FakeSupervisor(), stop=None, alive=None, beat_cancelled=False, connect=None)

    async def connect(dsn, **kw):
        w.connect = (dsn, kw)
        return w.db

    async def beat(slug, *, s=None, alive=None, every=60.0):
        w.alive = alive
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            w.beat_cancelled = True
            raise

    def signals(stop):
        w.stop = stop

    monkeypatch.setattr(processes, "configure", lambda name, s=None: SimpleNamespace(release="test"))
    monkeypatch.setattr(processes, "Db", SimpleNamespace(connect=connect))
    monkeypatch.setattr(processes, "compose", lambda s, db, metrics: w.sup)
    monkeypatch.setattr(processes, "heartbeat", beat)
    monkeypatch.setattr(processes, "stop_on_signals", signals)
    return w


@pytest.mark.parametrize(("up", "dead", "status"), [(True, (), 200), (True, ("sender",), 503), (False, (), 503)])
async def test_readyz_needs_the_database_and_every_part(up, dead, status):
    ops = await processes.worker_ops(FakeSupervisor(dead), Db(up), Metrics("worker"), "127.0.0.1", 0)
    try:
        code, body = await get(ops.bound_port, "/readyz")
        checks = json.loads(body)["checks"]
        assert code == status and checks.keys() == {"db", "parts"}
        assert (checks["parts"]["ok"], "sender" in checks["parts"]["detail"]) == (not dead, bool(dead))
        assert (await get(ops.bound_port, "/healthz"))[0] == 200
        assert b'rada_db_pool_connections{state="open"} 2.0' in (await get(ops.bound_port, "/metrics"))[1]
    finally:
        await ops.close()


async def test_a_stop_signal_stops_the_parts_within_the_grace_then_closes_the_adapters_and_the_pool(wired):
    s = Settings(ops_port=free_port(), worker_shutdown_seconds=2.5, worker_db_pool_max=6)
    task = asyncio.create_task(processes.run_worker(s))
    await asyncio.wait_for(wired.sup.ran.wait(), 5)
    assert wired.connect == (
        s.db_worker_dsn,
        {"max_size": 6, "statement_timeout_ms": s.db_worker_statement_timeout_ms},
    )
    assert (await get(s.ops_port, "/readyz"))[0] == 200
    assert wired.alive == wired.sup.healthy and wired.alive() is True
    wired.stop.set()
    await asyncio.wait_for(task, 5)
    assert (wired.sup.stopped_with, wired.beat_cancelled, wired.sup.closed, wired.db.closed) == (2.5, True, True, True)
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", s.ops_port)


async def test_a_part_that_ends_stops_the_rest_closes_everything_and_fails_the_process(wired):
    s = Settings(ops_port=free_port())
    task = asyncio.create_task(processes.run_worker(s))
    await asyncio.wait_for(wired.sup.ran.wait(), 5)
    wired.sup.ends.set()
    with pytest.raises(PartEnded, match="sender"):
        await asyncio.wait_for(task, 5)
    closes = (wired.sup.stopped_with, wired.beat_cancelled, wired.sup.closed, wired.db.closed)
    assert closes == (s.worker_shutdown_seconds, True, True, True)
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", s.ops_port)


async def test_settings_the_worker_refuses_close_the_pool_before_anything_runs(wired, monkeypatch):
    from rada.worker import compose

    monkeypatch.setattr(processes, "compose", compose)
    s = Settings(worker_jobs_off="no_such_job")
    with pytest.raises(ValueError, match="no_such_job"):
        await processes.run_worker(s)
    assert wired.db.closed and wired.alive is None and wired.stop is None


async def test_an_ops_port_in_use_closes_the_pool_and_fails_the_start(wired):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        with pytest.raises(OSError):
            await processes.run_worker(Settings(ops_port=taken.getsockname()[1]))
    assert wired.db.closed and wired.sup.stopped_with is None and wired.alive is None


async def test_a_pool_that_will_not_close_is_cut_at_the_bound(monkeypatch, caplog):
    monkeypatch.setattr(processes, "DB_CLOSE_SECONDS", 0.05)
    with caplog.at_level(logging.WARNING, "rada.ops.processes"):
        await asyncio.wait_for(processes.close_process(processes.WORKER, Db(close_hangs=True), None), 2)
    assert [r.event for r in caplog.records] == ["worker.pool_terminated"]


def test_the_unit_waits_for_the_grace_and_every_close_before_it_kills():
    stop = int(re.search(r"^TimeoutStopSec=(\d+)$", UNIT.read_text(encoding="utf-8"), re.M).group(1))
    grace = Settings.model_fields["worker_shutdown_seconds"].default
    assert grace + max(processes.OPS_CLOSE_SECONDS + processes.DB_CLOSE_SECONDS, closing.CLOSE_SECONDS) < stop
