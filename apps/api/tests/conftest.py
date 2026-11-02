import asyncio
import os

import asyncpg
import pytest

from rada.core.db import Db
from rada.core.settings import Settings
from rada.ops import migrate as m

TEST_DB = os.environ.get("RADA_TEST_DB") or f"rada_test_{os.getpid()}"
PG_FIXTURES = {"db_ready", "db_or_skip"}


def pytest_collection_modifyitems(items):
    """Every test that reaches the test database is marked `pg`, whatever its file is called: `-m "not pg"` never
    touches Postgres, and `-m pg` is the run that needs the heavy slot. `db_or_skip` asks for `db_ready` only at run
    time, so it is named here too."""
    for item in items:
        if PG_FIXTURES & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.pg)


def _settings() -> Settings:
    return Settings(db_name=TEST_DB)


def _dsn_for(role: str, s: Settings) -> str:
    base = s.db_admin_dsn.split("@")[-1]
    hostport = base.split("/")[0]
    return f"postgresql://{role}@{hostport}/{TEST_DB}"


@pytest.fixture(scope="session")
def db_ready():
    s = _settings()

    async def build():
        m.check_reset_target(s.db_admin_dsn, s.db_reset_port, s.allow_db_reset)
        try:
            await (await asyncpg.connect(s.db_admin_dsn, timeout=3)).close()
        except (OSError, TimeoutError) as e:
            pytest.fail(f"no Postgres answers at {s.db_admin_dsn.split('@')[-1]}; start the dev instance ({e})")
        await drop()
        await m.init_database(s.db_admin_dsn, TEST_DB, log=lambda *_: None)
        await m.migrate(_dsn_for("postgres", s), s.db_dir, log=lambda *_: None)

    async def drop():
        await m.drop_database(
            s.db_admin_dsn, TEST_DB, log=lambda *_: None, dev_port=s.db_reset_port, allow_other_port=s.allow_db_reset
        )

    asyncio.run(build())
    yield s
    asyncio.run(drop())


@pytest.fixture
async def admin(db_ready):
    con = await asyncpg.connect(_dsn_for("postgres", db_ready))
    try:
        yield con
    finally:
        await con.close()


async def _role_db(db_ready, role):
    db = await Db.connect(_dsn_for(role, db_ready), min_size=1, max_size=2)
    try:
        yield db
    finally:
        await db.close()


@pytest.fixture
async def api_db(db_ready):
    async for db in _role_db(db_ready, "rada_api"):
        yield db


@pytest.fixture
async def worker_db(db_ready):
    async for db in _role_db(db_ready, "rada_worker"):
        yield db


@pytest.fixture
async def listener_db(db_ready):
    async for db in _role_db(db_ready, "rada_listener"):
        yield db
