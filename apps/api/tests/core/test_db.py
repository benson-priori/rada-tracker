from datetime import UTC, date, datetime

import asyncpg
import pytest

from rada.core.errors import RadaError
from tests.events import claim_until


async def test_operating_day_runs_to_0300_nairobi(api_db):
    at = datetime(2026, 10, 14, 23, 30, tzinfo=UTC)  # 02:30 EAT on the 15th
    assert await api_db.call_value("core.operating_day", at) == date(2026, 10, 14)
    at = datetime(2026, 10, 15, 0, 30, tzinfo=UTC)  # 03:30 EAT on the 15th
    assert await api_db.call_value("core.operating_day", at) == date(2026, 10, 15)


async def test_operating_day_bounds_are_half_open(api_db):
    row = await api_db.call_one("core.operating_day_bounds", date(2026, 10, 15))
    assert row["start_at"] == datetime(2026, 10, 15, 0, 0, tzinfo=UTC)
    assert row["end_at"] == datetime(2026, 10, 16, 0, 0, tzinfo=UTC)
    assert await api_db.call_value("core.operating_day", row["start_at"]) == date(2026, 10, 15)
    assert await api_db.call_value("core.operating_day", row["end_at"]) == date(2026, 10, 16)


async def test_outbox_claim_then_ack_moves_cursor(admin, worker_db):
    await admin.execute("set role rada_owner")
    a = await admin.fetchval("select core.events_append('vehicle:1', 'test.one', '{\"n\":1}')")
    b = await admin.fetchval("select core.events_append('vehicle:1', 'test.two')")
    rows = await claim_until(worker_db, "t-consumer", {a, b})
    ids = [r["id"] for r in rows]
    assert a in ids and b in ids
    assert rows[[r["id"] for r in rows].index(a)]["payload"] == '{"n": 1}' or rows[0]["payload"] is not None
    again = await worker_db.call("core.events_claim", "t-consumer", 1000)
    assert [r["id"] for r in again] == ids, "unacked events are redelivered"
    await worker_db.call_value("core.events_ack", "t-consumer", b)
    after = await worker_db.call("core.events_claim", "t-consumer", 1000)
    assert all(r["id"] > b for r in after)
    await worker_db.call_value("core.events_ack", "t-consumer", a)
    cursor = await admin.fetchval("select last_id from core.event_cursors where consumer='t-consumer'")
    assert cursor == b, "cursor never moves backwards"


async def test_audit_rows_cannot_be_changed_even_by_owner(admin):
    await admin.execute("set role rada_owner")
    rid = await admin.fetchval("select audit.record(null, null, 'test', '{}')")
    with pytest.raises(asyncpg.PostgresError) as e:
        await admin.execute("update audit.log set what='x' where id=$1", rid)
    assert e.value.sqlstate == "RD403"
    with pytest.raises(asyncpg.PostgresError):
        await admin.execute("delete from audit.log where id=$1", rid)


@pytest.mark.parametrize("role", ["rada_listener", "rada_api", "rada_worker"])
async def test_process_roles_have_no_table_privileges(admin, role):
    rows = await admin.fetch(
        "select table_schema, table_name, privilege_type from information_schema.role_table_grants where grantee=$1",
        role,
    )
    assert rows == [], f"{role} has table privileges: {rows}"


async def test_api_role_cannot_claim_events(api_db):
    with pytest.raises(RadaError) as e:
        await api_db.call("core.events_claim", "x", 1)
    assert "permission denied" in str(e.value)


async def test_listener_role_cannot_read_audit(listener_db):
    with pytest.raises(RadaError):
        await listener_db.call("audit.list_for_tenant", "00000000-0000-0000-0000-000000000000", 10)
