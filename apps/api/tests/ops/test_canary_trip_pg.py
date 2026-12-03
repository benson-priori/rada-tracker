from dataclasses import replace
from datetime import timedelta

import asyncpg
import pytest

from rada.core.settings import Settings
from rada.ops import canary as c, canary_trip as ct
from tests.conftest import _dsn_for
from tests.ops.test_canary_trip import END, PRODUCTION_V1_OFF, stored


@pytest.fixture
async def source(db_ready):
    src = await ct.PgTripSource.connect(Settings(db_worker_dsn=_dsn_for("rada_worker", db_ready)))
    try:
        yield src
    finally:
        await src.close()


async def test_the_canary_reads_on_a_connection_that_cannot_write(source):
    assert await source.db.pool.fetchval("show transaction_read_only") == "on"
    with pytest.raises(asyncpg.ReadOnlySQLTransactionError):
        await source.db.pool.execute("create table canary_probe (x integer)")
    assert await source.positions("001000000000017", END - timedelta(hours=1), END) == []


async def test_the_drive_closes_on_the_migrated_active_thresholds_and_with_every_new_rule_off(source):
    active = await source.thresholds()
    for config in (active, replace(active, **PRODUCTION_V1_OFF)):
        drive = ct.plan(config, c.NAIROBI, END)
        assert ct.judge(drive, stored(drive.records), config).startswith("engines v2 and v3 closed a synthetic")
