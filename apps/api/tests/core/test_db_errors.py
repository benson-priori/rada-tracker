import asyncio
from datetime import UTC, date, datetime

import asyncpg
import pytest

from rada.core.db import Db
from rada.core.errors import DbBusy, DbUnavailable, Forbidden, GrantMissing, NotFound, RadaError, error_from_pg
from rada.devices.admin import DeviceAdmin
from tests.conftest import _dsn_for
from tests.fleet.test_fleet_pg import BOOTSTRAP


class FailingPool:
    def __init__(self, error: BaseException):
        self.error = error

    def acquire(self, timeout=None):
        error = self.error

        class Acquire:
            async def __aenter__(self):
                raise error

            async def __aexit__(self, *_):
                return False

            def __await__(self):
                raise error
                yield

        return Acquire()


def luhn_imei(prefix: str) -> str:
    digits = [int(c) for c in prefix]
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return prefix + str((10 - total % 10) % 10)


@pytest.mark.parametrize(
    "error",
    [ConnectionRefusedError("refused"), TimeoutError(), asyncpg.InterfaceError("pool is closing")],
)
async def test_an_unreachable_database_is_a_503_not_a_bare_exception(error):
    with pytest.raises(DbUnavailable) as e:
        await Db(FailingPool(error)).call("telemetry.positions_since", "x", None, 1)
    assert e.value.http_status == 503 and e.value.code == "db_unavailable"
    assert "refused" not in str(e.value) and "127.0.0.1" not in str(e.value)
    assert e.value.detail == {"stage": "acquire"} and e.value.__cause__ is error


async def test_an_exhausted_pool_fails_fast_instead_of_queueing_for_ever(db_ready):
    db = await Db.connect(_dsn_for("rada_api", db_ready), min_size=1, max_size=1, acquire_timeout_s=0.3)
    try:
        async with db.pool.acquire():
            started = asyncio.get_running_loop().time()
            with pytest.raises(DbUnavailable):
                await db.call_value("core.operating_day", datetime(2026, 10, 23, tzinfo=UTC))
            assert asyncio.get_running_loop().time() - started < 2
        assert isinstance(await db.call_value("core.operating_day", datetime(2026, 10, 23, tzinfo=UTC)), date)
    finally:
        await db.close()


@pytest.mark.parametrize(
    "error",
    [
        asyncpg.ConnectionDoesNotExistError("connection was closed"),
        asyncpg.exceptions.QueryCanceledError("canceling statement due to statement timeout"),
        asyncpg.exceptions.CannotConnectNowError("the database system is starting up"),
        asyncpg.exceptions.TooManyConnectionsError("sorry, too many clients already"),
    ],
)
def test_connection_loss_and_statement_timeouts_map_to_unavailable(error):
    err = error_from_pg(error)
    assert isinstance(err, DbUnavailable) and err.retryable
    assert err.detail == {"sqlstate": error.sqlstate}


@pytest.mark.parametrize(
    ("error", "sqlstate"),
    [
        (asyncpg.exceptions.DeadlockDetectedError("deadlock detected"), "40P01"),
        (asyncpg.exceptions.SerializationError("could not serialize access"), "40001"),
        (asyncpg.exceptions.LockNotAvailableError("canceling statement due to lock timeout"), "55P03"),
    ],
)
def test_a_transient_conflict_is_a_retryable_503_the_worker_can_tell_from_a_bug(error, sqlstate):
    err = error_from_pg(error)
    assert isinstance(err, DbBusy) and err.retryable
    assert (err.http_status, err.code, err.detail) == (503, "db_busy", {"sqlstate": sqlstate})
    assert "serialize" not in str(err) and "deadlock detected" not in str(err)


def test_only_transient_failures_are_retryable():
    assert not error_from_pg(asyncpg.exceptions.DivisionByZeroError("division by zero")).retryable
    assert not error_from_pg(asyncpg.exceptions.UniqueViolationError("duplicate key")).retryable
    assert not GrantMissing().retryable and not NotFound().retryable


def test_a_missing_grant_is_named_and_stays_a_500():
    err = error_from_pg(asyncpg.exceptions.InsufficientPrivilegeError("permission denied for function x"))
    assert isinstance(err, GrantMissing) and err.http_status == 500 and err.code == "grant_missing"


def test_unknown_sqlstates_stay_internal():
    err = error_from_pg(asyncpg.exceptions.DivisionByZeroError("division by zero"))
    assert type(err) is RadaError and err.http_status == 500


async def test_call_value_refuses_a_composite_result(api_db):
    imei = luhn_imei("35209308145233")
    await DeviceAdmin(api_db, BOOTSTRAP).add_to_stock(imei, "FMB150")
    with pytest.raises(TypeError, match="use call_one"):
        await api_db.call_value("telemetry.latest_for_device", BOOTSTRAP, imei)
    row = await api_db.call_one("telemetry.latest_for_device", BOOTSTRAP, imei)
    assert row["imei"] == imei


async def test_procedure_errors_still_carry_their_hint(api_db):
    with pytest.raises(NotFound) as e:
        await api_db.call_one("telemetry.latest_for_device", BOOTSTRAP, luhn_imei("35209308145299"))
    assert e.value.code == "device_not_found"


async def test_a_feature_the_package_lacks_is_a_403_carrying_feature_off(admin):
    tx = admin.transaction()
    await tx.start()
    try:
        await admin.execute(
            "create or replace function billing.feature_enabled(p_tenant uuid, p_feature text) returns boolean"
            " language sql stable set search_path = pg_catalog as $$ select false $$"
        )
        with pytest.raises(asyncpg.PostgresError) as e:
            await admin.execute("select billing.require_feature(gen_random_uuid(), 'alerts')")
    finally:
        await tx.rollback()
    err = error_from_pg(e.value)
    assert isinstance(err, Forbidden)
    assert (err.http_status, err.code) == (403, "feature_off")
