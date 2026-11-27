import asyncio
import json
import logging
import re
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from pydantic import ValidationError

from rada.adapters import closing
from rada.adapters.sms.fake import FakeSmsGateway
from rada.api import sms_wait
from rada.api.app import create_app
from rada.core.settings import Settings
from rada.ops import processes
from tests.identity.conftest import settings_for_tests
from tests.ops.test_listener_process import get
from tests.ops.test_worker_process import Db, free_port

DEPLOY = Path(__file__).resolve().parents[4] / "deploy"
UNIT = DEPLOY / "systemd" / "rada-api.service"


def make_app(s, db) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/client")
    async def client(request: Request) -> dict:
        return {"host": request.client.host}

    @app.get("/hang")
    async def hang() -> None:
        await asyncio.Event().wait()

    return app


async def fetch(port: int, path: str, headers: str = "") -> tuple[int, str, bytes]:
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n{headers}\r\n".encode())
    raw = await asyncio.wait_for(r.read(), 5)
    w.close()
    head, _, body = raw.partition(b"\r\n\r\n")
    return int(head.split()[1]), head.decode("latin-1").lower(), body


async def refused(port: int) -> bool:
    try:
        _, w = await asyncio.open_connection("127.0.0.1", port)
    except OSError:
        return True
    w.close()
    return False


@pytest.fixture
def wired(monkeypatch):
    w = SimpleNamespace(db=Db(), stop=None, connect=None)

    async def connect(dsn, **kw):
        w.connect = (dsn, kw)
        return w.db

    def signals(stop):
        w.stop = stop

    monkeypatch.setattr(processes, "configure", lambda name, s=None: SimpleNamespace(release="test"))
    monkeypatch.setattr(processes, "Db", SimpleNamespace(connect=connect))
    monkeypatch.setattr(processes, "stop_on_signals", signals)
    return w


async def started(s: Settings, wired, app=make_app) -> asyncio.Task:
    task = asyncio.create_task(processes.run_api(s, make_app=app))
    for _ in range(100):
        if task.done():
            task.result()
        if wired.stop is not None and not await refused(s.api_port):
            return task
        await asyncio.sleep(0.05)
    raise AssertionError("the api never started")


async def test_a_stop_signal_stops_the_server_then_closes_the_ops_server_and_the_pool(wired):
    s = Settings(api_port=free_port(), ops_port=free_port(), api_db_pool_max=4)
    task = await started(s, wired)
    # Connections are opened before the first request, never more of them than the pool may hold.
    assert wired.connect == (
        s.db_api_dsn,
        {"min_size": 4, "max_size": 4, "statement_timeout_ms": s.db_api_statement_timeout_ms},
    )
    for port in (s.api_port, s.ops_port):
        code, body = await get(port, "/readyz") if port == s.ops_port else (await fetch(port, "/readyz"))[::2]
        assert code == 200 and json.loads(body)["checks"].keys() == {"db", "http"}
    wired.stop.set()
    await asyncio.wait_for(task, 5)
    assert wired.db.closed and await refused(s.api_port) and await refused(s.ops_port)


async def test_readiness_fails_while_the_database_is_down(wired):
    wired.db = Db(up=False)
    s = Settings(api_port=free_port(), ops_port=free_port())
    task = await started(s, wired)
    try:
        code, body = await get(s.ops_port, "/readyz")
        checks = json.loads(body)["checks"]
        assert code == 503 and (checks["db"]["ok"], checks["http"]["ok"]) == (False, True)
    finally:
        wired.stop.set()
        await asyncio.wait_for(task, 5)


async def test_the_api_trusts_no_forwarded_header_and_names_no_server(wired):
    s = Settings(api_port=free_port())
    task = await started(s, wired)
    try:
        forged = "X-Forwarded-For: 203.0.113.9\r\nForwarded: for=203.0.113.9\r\nX-Forwarded-Proto: https\r\n"
        code, head, body = await fetch(s.api_port, "/client", forged)
        assert (code, json.loads(body)) == (200, {"host": "127.0.0.1"})
        assert not re.search(r"^server:", head, re.M)
    finally:
        wired.stop.set()
        await asyncio.wait_for(task, 5)


async def test_the_api_closes_the_gateways_its_app_built_beside_the_pool_and_one_that_fails_stops_neither(
    wired, caplog
):
    caplog.set_level(logging.WARNING, logger="rada.adapters")
    gateway = FakeSmsGateway()

    async def fails() -> None:
        raise ConnectionError("gone")

    def with_gateways(s, db) -> FastAPI:
        app = make_app(s, db)
        app.state.closers = [fails, gateway.aclose]
        return app

    s = Settings(api_port=free_port())
    task = await started(s, wired, with_gateways)
    wired.stop.set()
    await asyncio.wait_for(task, 5)
    assert gateway.closed and wired.db.closed
    assert [r.error for r in caplog.records if getattr(r, "event", None) == "api.close_failed"] == ["ConnectionError"]


def test_the_app_lists_only_the_gateways_it_built_so_a_callers_stays_the_callers():
    from rada.adapters.email import FakeEmailGateway

    passed = FakeSmsGateway()
    email = FakeEmailGateway()
    app = create_app(settings_for_tests(), SimpleNamespace(), otp_sms=passed)
    assert len(app.state.closers) == 2
    assert (
        create_app(
            settings_for_tests(), SimpleNamespace(), otp_sms=passed, notice_sms=passed, email_sender=email
        ).state.closers
        == []
    )
    assert not passed.closed and not email.closed


def test_the_app_drains_its_texts_still_on_their_way_before_its_gateways_close():
    assert create_app(settings_for_tests(), SimpleNamespace()).state.drains == [sms_wait.drain]


async def test_unfinished_work_gets_what_is_left_of_the_grace_before_the_gateways_close(wired):
    order = []

    async def drain(within: float) -> None:
        order.append(within)
        await asyncio.sleep(0.1)
        order.append("drained")

    async def close() -> None:
        order.append("closed")

    def with_work(s, db) -> FastAPI:
        app = make_app(s, db)
        app.state.drains, app.state.closers = [drain], [close]
        return app

    s = Settings(api_port=free_port(), api_shutdown_seconds=2)
    task = await started(s, wired, with_work)
    wired.stop.set()
    await asyncio.wait_for(task, 5)
    within, *rest = order
    assert 0 < within <= 2 and rest == ["drained", "closed"] and wired.db.closed


async def test_a_drain_that_overruns_is_cut_at_the_grace_and_the_gateways_still_close(wired, caplog):
    caplog.set_level(logging.WARNING, logger="rada.adapters")
    gateway = FakeSmsGateway()

    async def hangs(within: float) -> None:
        await asyncio.Event().wait()

    def with_work(s, db) -> FastAPI:
        app = make_app(s, db)
        app.state.drains, app.state.closers = [hangs], [gateway.aclose]
        return app

    s = Settings(api_port=free_port(), api_shutdown_seconds=1)
    task = await started(s, wired, with_work)
    wired.stop.set()
    await asyncio.wait_for(task, 4)
    assert gateway.closed and wired.db.closed
    assert [r.error for r in caplog.records if getattr(r, "event", None) == "api.drain_failed"] == ["TimeoutError"]


async def test_a_request_still_running_at_the_stop_is_cut_at_the_grace(wired):
    s = Settings(api_port=free_port(), api_shutdown_seconds=1)
    task = await started(s, wired)
    _, w = await asyncio.open_connection("127.0.0.1", s.api_port)
    w.write(b"GET /hang HTTP/1.1\r\nHost: x\r\n\r\n")
    await w.drain()
    await asyncio.sleep(0.2)
    wired.stop.set()
    await asyncio.wait_for(task, 4)
    w.close()
    assert wired.db.closed


async def test_an_api_port_in_use_closes_the_ops_server_and_the_pool_and_fails_the_start(wired):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        s = Settings(api_port=taken.getsockname()[1], ops_port=free_port())
        with pytest.raises(SystemExit):
            await asyncio.wait_for(processes.run_api(s, make_app=make_app), 5)
    assert wired.db.closed and await refused(s.ops_port)


async def test_an_app_that_fails_to_build_closes_the_pool_before_anything_serves(wired):
    def broken(s, db):
        raise RuntimeError("no app")

    with pytest.raises(RuntimeError, match="no app"):
        await processes.run_api(Settings(api_port=free_port()), make_app=broken)
    assert wired.db.closed and wired.stop is None


def test_the_api_binds_to_loopback_only():
    with pytest.raises(ValidationError):
        Settings(api_host="0.0.0.0")


def test_the_unit_waits_for_the_grace_and_every_close_before_it_kills():
    stop = int(re.search(r"^TimeoutStopSec=(\d+)$", UNIT.read_text(encoding="utf-8"), re.M).group(1))
    grace = Settings.model_fields["api_shutdown_seconds"].default
    tail = max(processes.OPS_CLOSE_SECONDS + processes.DB_CLOSE_SECONDS, closing.CLOSE_SECONDS)
    assert grace + closing.DRAIN_SLACK + tail < stop, "the drains share the grace, so only their slack adds"


def test_the_unit_caddy_and_deploy_name_the_port_the_api_listens_on():
    s = Settings(_env_file=None)
    unit = UNIT.read_text(encoding="utf-8")
    assert f"127.0.0.1:{s.api_port})" in unit and "Environment=RADA_OPS_PORT=9102" in unit
    assert re.search(r"^ExecStart=\S+/radactl api run$", unit, re.M)
    assert f"reverse_proxy {s.api_host}:{s.api_port} {{" in (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
    assert f"http://{s.api_host}:{s.api_port}/readyz" in (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
