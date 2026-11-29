"""A connection whose network goes silent (a dead NAT entry, a pulled cable) answers nothing and closes nothing, so
`statement_timeout` never fires: the server is not running anything. Every call must still end, as `DbUnavailable`,
shortly after the role's statement limit, and the pool must serve again once the network is back."""

import asyncio
import time
from datetime import UTC, datetime

import pytest

from rada.core.db import Db, command_timeout_s
from rada.core.errors import DbUnavailable
from tests.conftest import TEST_DB, _dsn_for


class Relay:
    """Forwards TCP to Postgres; while `silent`, it reads and drops every byte in both directions."""

    def __init__(self, host: str, port: int):
        self.target = (host, port)
        self.silent = False
        self.server: asyncio.Server | None = None
        self.tasks: set[asyncio.Task] = set()

    async def start(self) -> int:
        self.server = await asyncio.start_server(self._client, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        up_reader, up_writer = await asyncio.open_connection(*self.target)
        for src, dst in ((reader, up_writer), (up_reader, writer)):
            task = asyncio.create_task(self._pump(src, dst))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    async def _pump(self, src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
        try:
            while data := await src.read(65536):
                if not self.silent:
                    dst.write(data)
                    await dst.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            dst.close()

    async def close(self) -> None:
        for task in list(self.tasks):
            task.cancel()
        if self.server:
            self.server.close()


@pytest.fixture
async def relay(db_ready):
    host, port = _dsn_for("rada_api", db_ready).split("@")[1].split("/")[0].rsplit(":", 1)
    r = Relay(host, int(port))
    yield r, await r.start()
    await r.close()


async def test_a_silent_network_fails_the_call_soon_after_the_role_limit_and_the_pool_recovers(relay):
    r, port = relay
    db = await Db.connect(
        f"postgresql://rada_api@127.0.0.1:{port}/{TEST_DB}", min_size=1, max_size=1, statement_timeout_ms=500
    )
    try:
        assert await db.call("identity.list_role_permissions")

        r.silent = True
        started = time.monotonic()
        with pytest.raises(DbUnavailable) as stalled:
            await asyncio.wait_for(db.call("identity.list_role_permissions"), 15)
        assert time.monotonic() - started < 4
        assert stalled.value.detail == {"stage": "query"}

        r.silent = False
        assert await asyncio.wait_for(db.call_value("core.operating_day", datetime.now(UTC)), 15)
    finally:
        r.silent = False
        db.pool.terminate()


def test_every_pool_is_bounded_a_second_above_its_statement_limit():
    assert [command_timeout_s(ms) for ms in (2000, 5000, 60000, None)] == [3.0, 6.0, 61.0, 65.0]
