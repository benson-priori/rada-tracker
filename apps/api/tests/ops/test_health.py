import asyncio
import json

import httpx
import pytest
from fastapi import FastAPI

from rada.core.errors import DbBusy
from rada.core.settings import Settings
from rada.ops import health as h
from rada.ops.metrics import Metrics


async def ok_check():
    return None


async def false_check():
    return False


async def raising_check():
    raise ConnectionError("gateway unreachable")


async def slow_check():
    await asyncio.sleep(1)


async def http_get(port: int, path: str, method: str = "GET") -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nUser-Agent: test\r\n\r\n".encode())
    await writer.drain()
    raw = await reader.read()
    writer.close()
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    status = int(lines[0].split()[1])
    headers = {k.lower(): v for k, v in (line.split(": ", 1) for line in lines[1:])}
    return status, headers, body


def test_alive_reports_process_and_uptime():
    body = h.Health("api").alive()
    assert body["status"] == "ok" and body["process"] == "api" and body["uptime_seconds"] >= 0


async def test_ready_without_checks_is_ok():
    ok, body = await h.Health("api").ready()
    assert ok is True and body == {"status": "ok", "process": "api", "checks": {}}


async def test_ready_reports_false_exception_and_timeout():
    hl = h.Health(
        "worker",
        checks={"good": ok_check, "flag": false_check, "boom": raising_check, "slow": slow_check},
        timeout=0.05,
    )
    ok, body = await hl.ready()
    assert ok is False and body["status"] == "fail"
    assert body["checks"]["good"]["ok"] is True
    assert body["checks"]["flag"]["ok"] is False
    assert body["checks"]["boom"] == {
        "ok": False,
        "detail": "ConnectionError: gateway unreachable",
        "seconds": body["checks"]["boom"]["seconds"],
    }
    assert body["checks"]["slow"]["detail"] == "timeout after 0.05s"


async def test_ready_with_database_uses_a_procedure_every_role_may_call(ops_db):
    ok, body = await h.Health("api", db=ops_db).ready()
    assert ok is True and body["checks"]["db"]["ok"] is True


async def test_ready_with_unreachable_database_fails_fast():
    class Dead:
        async def call_value(self, *_):
            raise OSError("connection refused")

    ok, body = await h.Health("api", db=Dead(), timeout=0.5).ready()
    assert ok is False and "OSError" in body["checks"]["db"]["detail"]


def test_ops_server_refuses_non_loopback_bind():
    with pytest.raises(ValueError):
        h.OpsServer(h.Health("api"), host="0.0.0.0")


async def test_ops_server_serves_healthz_readyz_and_metrics():
    hl = h.Health("listener", checks={"flag": false_check})
    m = Metrics("listener")
    srv = await h.OpsServer(hl, m, port=0).start()
    try:
        status, headers, body = await http_get(srv.bound_port, "/healthz")
        assert status == 200 and headers["content-type"] == "application/json" and json.loads(body)["status"] == "ok"
        assert headers["cache-control"] == "no-store" and headers["connection"] == "close"
        status, _, body = await http_get(srv.bound_port, "/readyz?verbose=1")
        assert status == 503 and json.loads(body)["checks"]["flag"]["ok"] is False
        status, headers, body = await http_get(srv.bound_port, "/metrics")
        assert (
            status == 200 and headers["content-type"].startswith("text/plain; version=") and b"rada_build_info" in body
        )
        status, _, _ = await http_get(srv.bound_port, "/nope")
        assert status == 404
        status, _, _ = await http_get(srv.bound_port, "/healthz", method="POST")
        assert status == 405
        status, headers, body = await http_get(srv.bound_port, "/healthz", method="HEAD")
        assert status == 200 and body == b"" and int(headers["content-length"]) > 0
    finally:
        await srv.close()


async def test_ops_server_drops_garbage_without_crashing():
    srv = await h.OpsServer(h.Health("x"), port=0).start()
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", srv.bound_port)
        writer.write(b"\xff\xfe not http at all\r\n\r\n")
        await writer.drain()
        assert (await reader.read()).startswith(b"HTTP/1.1 405")
        writer.close()
        status, _, _ = await http_get(srv.bound_port, "/healthz")
        assert status == 200
    finally:
        await srv.close()


async def test_fastapi_router_mirrors_the_ops_server():
    hl = h.Health("api", checks={"flag": false_check})
    app = FastAPI()
    app.include_router(h.router(hl))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        r = await client.get("/healthz")
        assert r.status_code == 200 and r.json()["process"] == "api" and r.headers["cache-control"] == "no-store"
        r = await client.get("/readyz")
        assert r.status_code == 503 and r.json()["checks"]["flag"]["ok"] is False
        hl.checks.clear()
        assert (await client.get("/readyz")).status_code == 200


def test_ping_is_a_noop_without_a_key_and_validates_the_slug():
    s = Settings(healthchecks_ping_key=None)
    assert h.ping("nightly-backup", s=s) is False
    with pytest.raises(ValueError):
        h.ping("Nightly Backup", s=s)
    with pytest.raises(ValueError):
        h.ping("../admin", s=s)


def test_ping_is_a_noop_with_an_empty_key_as_env_example_ships_it(http_recorder):
    """`RADA_HEALTHCHECKS_PING_KEY=` reads as an empty secret, not None; posting it hits `//slug` and gets a 400."""
    s = Settings(healthchecks_ping_key="", healthchecks_base_url=http_recorder.url)
    assert h.ping("nightly-backup", "start", s=s) is False
    assert http_recorder.hits == []


def test_ping_posts_start_success_and_fail_to_the_configured_base(http_recorder):
    s = Settings(healthchecks_ping_key="k3y", healthchecks_base_url=http_recorder.url)
    assert h.ping("nightly-backup", "start", s=s) is True
    assert h.ping("nightly-backup", s=s) is True
    assert h.ping("nightly-backup", "fail", s=s, body="RuntimeError: disk full") is True
    assert [(m, p) for m, p, _ in http_recorder.hits] == [
        ("POST", "/k3y/nightly-backup/start"),
        ("POST", "/k3y/nightly-backup"),
        ("POST", "/k3y/nightly-backup/fail"),
    ]
    assert http_recorder.hits[2][2] == b"RuntimeError: disk full"


def test_ping_returns_false_on_server_error_and_unreachable_host(http_recorder):
    http_recorder.status = 500
    s = Settings(healthchecks_ping_key="k", healthchecks_base_url=http_recorder.url)
    assert h.ping("x", s=s) is False
    dead = Settings(healthchecks_ping_key="k", healthchecks_base_url="http://127.0.0.1:1")
    assert h.ping("x", s=dead, timeout=0.5) is False


async def test_job_pings_and_records_metrics(http_recorder):
    s = Settings(healthchecks_ping_key="k", healthchecks_base_url=http_recorder.url)
    m = Metrics("worker")
    async with h.job("hesabu", s=s, metrics=m):
        pass
    with pytest.raises(RuntimeError):
        async with h.job("hesabu", s=s, metrics=m):
            raise RuntimeError("password=hunter2 host=10.0.0.5")
    paths = [p for _, p, _ in http_recorder.hits]
    assert paths == ["/k/hesabu/start", "/k/hesabu", "/k/hesabu/start", "/k/hesabu/fail"]
    assert http_recorder.hits[3][2] == b"RuntimeError"
    text = m.render().decode()
    assert 'rada_job_runs_total{job="hesabu",result="ok"} 1.0' in text
    assert 'rada_job_runs_total{job="hesabu",result="fail"} 1.0' in text


class PgLike(Exception):
    sqlstate = "28P01"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ConnectionError('connect to "10.0.0.5" as "rada_worker" password=hunter2'), "ConnectionError"),
        (PgLike('password authentication failed for user "rada_worker"'), "PgLike 28P01"),
        (DbBusy("deadlock on core.events host=10.0.0.5", detail={"sqlstate": "40P01"}), "DbBusy db_busy"),
        (SystemExit("rada_worker@10.0.0.5"), "SystemExit"),
    ],
)
def test_a_failure_reason_carries_the_type_and_code_but_never_the_text(error, reason):
    assert h.failure_reason(error) == reason


async def cancel(task: asyncio.Task) -> None:
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_heartbeat_pings_until_cancelled(http_recorder):
    s = Settings(healthchecks_ping_key="k", healthchecks_base_url=http_recorder.url)
    task = asyncio.create_task(h.heartbeat("listener-heartbeat", every=0.01, s=s))
    try:
        assert await http_recorder.await_hits(3), "the heartbeat keeps pinging until it is cancelled"
    finally:
        await cancel(task)
    assert all(p == "/k/listener-heartbeat" for _, p, _ in http_recorder.hits)


async def test_heartbeat_skips_the_ping_while_the_process_is_not_alive(http_recorder):
    s = Settings(healthchecks_ping_key="k", healthchecks_base_url=http_recorder.url)
    state = {"alive": False}
    task = asyncio.create_task(h.heartbeat("listener-heartbeat", every=0.01, s=s, alive=lambda: state["alive"]))
    try:
        assert await http_recorder.await_hits(1, timeout=0.3) is False, (
            "a process that reports itself down must not reassure healthchecks"
        )
        state["alive"] = True
        assert await http_recorder.await_hits(1)
    finally:
        await cancel(task)
