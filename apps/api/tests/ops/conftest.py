import asyncio
import http.server
import os
import shutil
import subprocess
import sys
import threading
from functools import cache
from pathlib import Path

import asyncpg
import pytest

from rada.core.db import Db
from tests.conftest import _dsn_for

REPO = Path(__file__).resolve().parents[4]
GIT_BASH = (
    r"C:\Program Files\Git\bin\bash.exe",
    r"C:\Program Files\Git\usr\bin\bash.exe",
    r"C:\Program Files (x86)\Git\bin\bash.exe",
)


def works(candidate: str) -> bool:
    try:
        return subprocess.run([candidate, "-c", "true"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@cache
def find_bash() -> str | None:
    """A bash that actually runs. On Windows C:\\Windows\\System32\\bash.exe is the WSL stub and fails
    with "no installed distributions", so every candidate is probed before it is used."""
    candidates = [os.environ.get("RADA_BASH")]
    if sys.platform == "win32":
        candidates += list(GIT_BASH)
    candidates.append(shutil.which("bash"))
    for candidate in candidates:
        if candidate and Path(candidate).exists() and works(candidate):
            return candidate
    return None


@pytest.fixture(scope="session")
def bash() -> str:
    found = find_bash()
    if found is None:
        pytest.skip("no working bash (on Windows install Git Bash, or set RADA_BASH)")
    return found


@pytest.fixture
def db_or_skip(request):
    try:
        return request.getfixturevalue("db_ready")
    except Exception as e:
        pytest.skip(f"database not available: {type(e).__name__}: {str(e)[:120]}")


@pytest.fixture
async def rolled_back(db_or_skip):
    """A superuser connection inside a transaction that is always rolled back, for role tests: roles are
    cluster-wide, so a test that creates one must leave nothing behind."""
    con = await asyncpg.connect(_dsn_for("postgres", db_or_skip))
    tr = con.transaction()
    await tr.start()
    try:
        yield con
    finally:
        await tr.rollback()
        await con.close()


@pytest.fixture
async def ops_db(db_or_skip):
    db = await Db.connect(_dsn_for("rada_api", db_or_skip), min_size=1, max_size=2)
    try:
        yield db
    finally:
        await db.close()


class _Recorder(http.server.BaseHTTPRequestHandler):
    hits: list[tuple[str, str, bytes]] = []
    status = 200
    condition: threading.Condition

    def _record(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        cls = type(self)
        with cls.condition:
            cls.hits.append((self.command, self.path, body))
            cls.condition.notify_all()
        self.send_response(cls.status)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"OK")

    do_POST = _record
    do_GET = _record

    def log_message(self, *args):
        pass

    @classmethod
    def wait_for_hits(cls, count: int, timeout: float = 10.0) -> bool:
        with cls.condition:
            return cls.condition.wait_for(lambda: len(cls.hits) >= count, timeout)

    @classmethod
    async def await_hits(cls, count: int, timeout: float = 10.0) -> bool:
        return await asyncio.to_thread(cls.wait_for_hits, count, timeout)


@pytest.fixture
def http_recorder():
    handler = type("Recorder", (_Recorder,), {"hits": [], "status": 200, "condition": threading.Condition()})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    handler.url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield handler
    finally:
        server.shutdown()
        server.server_close()
