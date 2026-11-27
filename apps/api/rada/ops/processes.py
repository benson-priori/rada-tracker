import asyncio
import contextlib
import logging
import signal
from collections.abc import Callable, Iterator, Sequence
from typing import Any

import uvicorn

from rada.adapters.closing import Closer, Drain, close_all, drain_all
from rada.core.db import Db
from rada.core.settings import Settings, settings
from rada.devices.listener import Listener
from rada.devices.main import open_listener
from rada.ops.health import Health, OpsServer, heartbeat, router
from rada.ops.metrics import DbPoolCollector, ListenerCollector, Metrics
from rada.ops.observability import configure
from rada.worker import Supervisor, compose

LISTENER = "listener"
WORKER = "worker"
API = "api"
OPS_CLOSE_SECONDS = 1.0
DB_CLOSE_SECONDS = 3.0
log = logging.getLogger("rada.ops.processes")


def tcp_check(listener: Listener):
    async def check() -> bool:
        return listener.is_serving()

    return check


async def listener_ops(listener: Listener, db: Any, metrics: Metrics, host: str, port: int) -> OpsServer:
    metrics.registry.register(ListenerCollector(listener))
    metrics.registry.register(DbPoolCollector(db))
    health = Health(LISTENER, db=db, checks={"tcp": tcp_check(listener)})
    return await OpsServer(health, metrics, host, port).start()


def stop_on_signals(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError, AttributeError, ValueError):
            loop.add_signal_handler(sig, stop.set)


async def serve_until(listener: Listener, stop: asyncio.Event) -> None:
    serving = asyncio.ensure_future(listener.serve_forever())
    stopping = asyncio.ensure_future(stop.wait())
    try:
        await asyncio.wait({serving, stopping}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        stopping.cancel()
    if not serving.done():
        log.info("listener stopping on signal")
        await listener.close()
    (outcome,) = await asyncio.gather(serving, return_exceptions=True)
    if isinstance(outcome, BaseException) and not isinstance(outcome, asyncio.CancelledError):
        raise outcome


async def run_listener(s: Settings | None = None) -> None:
    s = s or settings()
    obs = configure(LISTENER, s=s)
    metrics = Metrics(LISTENER, obs.release)
    listener, db = await open_listener(s, hooks=metrics.listener_hooks())
    ops = await listener_ops(listener, db, metrics, s.ops_host, s.ops_port) if s.ops_port else None
    log.info("listener ready", extra={"port": s.listener_port, "ops_port": ops.bound_port if ops else None})
    stop = asyncio.Event()
    stop_on_signals(stop)
    try:
        await serve_until(listener, stop)
    finally:
        if ops is not None:
            await ops.close()
        await listener.close()
        await db.close()


def listener_main() -> None:
    asyncio.run(run_listener())


async def worker_ops(supervisor: Supervisor, db: Any, metrics: Metrics, host: str, port: int) -> OpsServer:
    metrics.registry.register(DbPoolCollector(db))
    health = Health(WORKER, db=db, checks={"parts": supervisor.check})
    return await OpsServer(health, metrics, host, port).start()


async def close_process(process: str, db: Any, ops: OpsServer | None) -> None:
    """The rest of the unit's TimeoutStopSec after the grace: the ops server, then the pool. asyncpg terminates a
    pool whose close is cut short, which drops its connections."""
    if ops is not None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(ops.close(), OPS_CLOSE_SECONDS)
    try:
        await asyncio.wait_for(db.close(), DB_CLOSE_SECONDS)
    except TimeoutError:
        log.warning(f"{process} pool terminated at the stop bound", extra={"event": f"{process}.pool_terminated"})


async def run_worker(s: Settings | None = None) -> None:
    s = s or settings()
    obs = configure(WORKER, s=s)
    metrics = Metrics(WORKER, obs.release)
    db = await Db.connect(
        s.db_worker_dsn, max_size=s.worker_db_pool_max, statement_timeout_ms=s.db_worker_statement_timeout_ms
    )
    try:
        supervisor = compose(s, db, metrics)
        ops = await worker_ops(supervisor, db, metrics, s.ops_host, s.ops_port) if s.ops_port else None
    except BaseException:
        await close_process(WORKER, db, None)
        raise
    beat = asyncio.ensure_future(heartbeat("worker-heartbeat", s=s, alive=supervisor.healthy))
    log.info("worker ready", extra={"parts": supervisor.names, "ops_port": ops.bound_port if ops else None})
    stop = asyncio.Event()
    stop_on_signals(stop)
    try:
        await supervisor.run_until(stop)
    finally:
        await supervisor.stop(s.worker_shutdown_seconds)
        beat.cancel()
        await asyncio.gather(beat, return_exceptions=True)
        await asyncio.gather(supervisor.close(), close_process(WORKER, db, ops))


def worker_main() -> None:
    asyncio.run(run_worker())


class ApiServer(uvicorn.Server):
    """Stops on `should_exit`, set from the process's own signal handling: uvicorn's would re-raise SIGTERM after
    serving, which kills the process before the pool closes."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


def api_server(s: Settings, app: Any) -> ApiServer:
    """Behind nginx on loopback: nginx's log has the client and a callback's path cut before its secret, so uvicorn
    logs no access line (it would carry nginx's address, the raw query and the path secret), and the client address
    comes from `client_ip`, not from forwarded headers."""
    return ApiServer(
        uvicorn.Config(
            app,
            host=s.api_host,
            port=s.api_port,
            log_config=None,
            access_log=False,
            proxy_headers=False,
            server_header=False,
            ws="none",
            lifespan="on",
            timeout_graceful_shutdown=s.api_shutdown_seconds,
        )
    )


def serving(server: uvicorn.Server):
    async def check() -> bool:
        return server.started and not server.should_exit

    return check


async def api_ops(health: Health, db: Any, metrics: Metrics, host: str, port: int) -> OpsServer:
    metrics.registry.register(DbPoolCollector(db))
    return await OpsServer(health, metrics, host, port).start()


async def serve_api(server: uvicorn.Server, stop: asyncio.Event) -> None:
    async def exit_on_stop() -> None:
        await stop.wait()
        log.info("api stopping on signal")
        server.should_exit = True

    watcher = asyncio.ensure_future(exit_on_stop())
    try:
        await server.serve()
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


async def run_api(s: Settings | None = None, *, make_app: Callable[[Settings, Db], Any]) -> None:
    s = s or settings()
    obs = configure(API, s=s)
    metrics = Metrics(API, obs.release)
    # Connections are opened before the first request rather than on the request that needs them, so a burst after a
    # quiet spell does not pay for a handshake inside its own acquire deadline.
    db = await Db.connect(
        s.db_api_dsn,
        min_size=min(4, s.api_db_pool_max),
        max_size=s.api_db_pool_max,
        statement_timeout_ms=s.db_api_statement_timeout_ms,
    )
    ops = None
    closers: Sequence[Closer] = ()
    drains: Sequence[Drain] = ()
    stop = asyncio.Event()
    stopped = asyncio.ensure_future(stopped_at(stop))
    try:
        app = make_app(s, db)
        closers = getattr(app.state, "closers", ())
        drains = getattr(app.state, "drains", ())
        server = api_server(s, app)
        health = Health(API, db=db, checks={"http": serving(server)})
        app.include_router(router(health))
        ops = await api_ops(health, db, metrics, s.ops_host, s.ops_port) if s.ops_port else None
        log.info("api starting", extra={"port": s.api_port, "ops_port": ops.bound_port if ops else None})
        stop_on_signals(stop)
        await serve_api(server, stop)
    finally:
        stop.set()
        left = await stopped + s.api_shutdown_seconds - asyncio.get_running_loop().time()
        await drain_all(drains, API, max(0.0, left))
        await asyncio.gather(close_all(closers, API), close_process(API, db, ops))


async def stopped_at(stop: asyncio.Event) -> float:
    """When the process was told to stop: the app's drains (`app.state.drains`) get what is left of the requests'
    grace after it, so they finish before the gateways they use close and the stop's tail is unchanged."""
    await stop.wait()
    return asyncio.get_running_loop().time()


def api_main() -> None:
    from rada.api.app import create_app

    asyncio.run(run_api(make_app=create_app))
