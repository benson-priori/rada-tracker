import asyncio
import json
import logging
import re
import time
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from rada.core.errors import RadaError
from rada.core.settings import Settings, settings
from rada.ops.metrics import Metrics

log = logging.getLogger("rada.ops.health")
Check = Callable[[], Awaitable[object]]
LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,99}$")
JSON = "application/json"
TEXT = "text/plain; charset=utf-8"
REASONS = {200: "OK", 404: "Not Found", 405: "Method Not Allowed", 503: "Service Unavailable"}
State = Literal["start", "success", "fail"]
_SUFFIX = {"start": "/start", "success": "", "fail": "/fail"}


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str
    seconds: float


class Health:
    def __init__(
        self, process: str, *, db: Any = None, checks: Mapping[str, Check] | None = None, timeout: float = 2.0
    ):
        self.process = process
        self.db = db
        self.timeout = timeout
        self.checks: dict[str, Check] = dict(checks or {})
        self.started = time.monotonic()

    def add_check(self, name: str, check: Check) -> None:
        self.checks[name] = check

    def alive(self) -> dict[str, Any]:
        return {"status": "ok", "process": self.process, "uptime_seconds": round(time.monotonic() - self.started, 1)}

    async def ready(self) -> tuple[bool, dict[str, Any]]:
        checks: dict[str, Check] = {}
        if self.db is not None:
            checks["db"] = self._db_check
        checks.update(self.checks)
        results = await asyncio.gather(*(self._run(name, check) for name, check in checks.items()))
        ok = all(r.ok for r in results)
        body = {
            "status": "ok" if ok else "fail",
            "process": self.process,
            "checks": {r.name: {"ok": r.ok, "detail": r.detail, "seconds": r.seconds} for r in results},
        }
        return ok, body

    async def _db_check(self) -> None:
        await self.db.call_value("core.operating_day", datetime.now(UTC))

    async def _run(self, name: str, check: Check) -> CheckResult:
        t0 = time.monotonic()
        try:
            out = await asyncio.wait_for(check(), self.timeout)
            ok = out is not False
            detail = "" if out is None or isinstance(out, bool) else str(out)[:200]
        except TimeoutError:
            ok, detail = False, f"timeout after {self.timeout}s"
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"[:200]
        return CheckResult(name, ok, detail, round(time.monotonic() - t0, 4))


class OpsServer:
    def __init__(self, health: Health, metrics: Metrics | None = None, host: str = "127.0.0.1", port: int = 0):
        if host not in LOOPBACK:
            raise ValueError(f"the ops server binds to loopback only, not {host!r}")
        self.health = health
        self.metrics = metrics
        self.host = host
        self.port = port
        self.server: asyncio.AbstractServer | None = None

    async def start(self) -> "OpsServer":
        self.server = await asyncio.start_server(self._handle, self.host, self.port, limit=16384)
        log.info("ops server listening", extra={"host": self.host, "port": self.bound_port})
        return self

    @property
    def bound_port(self) -> int:
        return self.server.sockets[0].getsockname()[1]

    async def close(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), 5)
            for _ in range(64):
                header = await asyncio.wait_for(reader.readline(), 5)
                if header in (b"\r\n", b"\n", b""):
                    break
            parts = line.decode("latin-1").split()
            if len(parts) < 2 or parts[0] not in ("GET", "HEAD"):
                await self._respond(writer, 405, TEXT, b"method not allowed\n")
                return
            status, ctype, body = await self._route(parts[1].split("?", 1)[0])
            await self._respond(writer, status, ctype, b"" if parts[0] == "HEAD" else body, len(body))
        except (TimeoutError, ConnectionError, asyncio.IncompleteReadError, UnicodeDecodeError):
            pass
        finally:
            writer.close()

    async def _route(self, path: str) -> tuple[int, str, bytes]:
        if path == "/healthz":
            return 200, JSON, json.dumps(self.health.alive()).encode()
        if path == "/readyz":
            ok, body = await self.health.ready()
            return (200 if ok else 503), JSON, json.dumps(body).encode()
        if path == "/metrics" and self.metrics is not None:
            return 200, self.metrics.content_type, self.metrics.render()
        return 404, TEXT, b"not found\n"

    async def _respond(
        self, writer: asyncio.StreamWriter, status: int, ctype: str, body: bytes, length: int | None = None
    ) -> None:
        head = (
            f"HTTP/1.1 {status} {REASONS[status]}\r\nContent-Type: {ctype}\r\n"
            f"Content-Length: {len(body) if length is None else length}\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(head + body)
        await writer.drain()


def router(health: Health) -> Any:
    from fastapi import APIRouter
    from fastapi.responses import JSONResponse

    r = APIRouter()

    @r.get("/healthz", include_in_schema=False)
    async def healthz() -> JSONResponse:
        return JSONResponse(health.alive(), headers={"Cache-Control": "no-store"})

    @r.get("/readyz", include_in_schema=False)
    async def readyz() -> JSONResponse:
        ok, body = await health.ready()
        return JSONResponse(body, status_code=200 if ok else 503, headers={"Cache-Control": "no-store"})

    return r


def ping(
    slug: str, state: State = "success", *, s: Settings | None = None, body: str = "", timeout: float = 5.0
) -> bool:
    if not SLUG_RE.match(slug):
        raise ValueError(f"bad healthchecks slug {slug!r}")
    if state not in _SUFFIX:
        raise ValueError(f"bad healthchecks state {state!r}")
    s = s or settings()
    if s.healthchecks_ping_key is None or not s.healthchecks_ping_key.get_secret_value():
        return False
    url = f"{s.healthchecks_base_url.rstrip('/')}/{s.healthchecks_ping_key.get_secret_value()}/{slug}{_SUFFIX[state]}"
    req = urllib.request.Request(
        url, data=body.encode("utf-8")[:100_000], method="POST", headers={"User-Agent": "rada-ops"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, OSError, ValueError) as e:
        log.warning("healthchecks ping failed", extra={"slug": slug, "state": state, "error": str(e)[:200]})
        return False


async def aping(
    slug: str, state: State = "success", *, s: Settings | None = None, body: str = "", timeout: float = 5.0
) -> bool:
    return await asyncio.to_thread(ping, slug, state, s=s, body=body, timeout=timeout)


def failure_reason(e: BaseException) -> str:
    """A failure as healthchecks.io may see it: the type and a code, never the text, which can name a host, role
    or database. The full error stays in the journal."""
    code = e.code if isinstance(e, RadaError) else getattr(e, "sqlstate", None)
    return f"{type(e).__name__} {code}" if isinstance(code, str) and code else type(e).__name__


@asynccontextmanager
async def job(slug: str, *, s: Settings | None = None, metrics: Metrics | None = None) -> AsyncIterator[None]:
    await aping(slug, "start", s=s)
    t0 = time.monotonic()
    result = "ok"
    try:
        yield
    except BaseException as e:
        result = "fail"
        await aping(slug, "fail", s=s, body=failure_reason(e))
        raise
    else:
        await aping(slug, "success", s=s)
    finally:
        if metrics is not None:
            metrics.job_runs.labels(slug, result).inc()
            metrics.job_seconds.labels(slug).observe(time.monotonic() - t0)


async def heartbeat(
    slug: str, *, every: float = 60.0, s: Settings | None = None, alive: Callable[[], bool] | None = None
) -> None:
    while True:
        if alive is None or alive():
            await aping(slug, "success", s=s)
        await asyncio.sleep(every)
