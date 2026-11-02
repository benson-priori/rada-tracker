"""A prune that waits on a row another session is changing keeps it when the change makes it live again. Each needs two
sessions, so pgTAP cannot hold it: session A changes the row and holds it, the worker's prune waits, A commits, and
the row is still there."""

import asyncio
from datetime import UTC, datetime, timedelta

from tests.fleet.test_fleet_pg import digits, owner_and_tenant

HELD = 1.0


async def waits_then_returns(admin, prune: asyncio.Task) -> None:
    await asyncio.sleep(HELD)
    assert not prune.done(), "the prune did not wait on the held row"
    await admin.execute("commit")
    await asyncio.wait_for(prune, 10)


async def settled(admin) -> None:
    if admin.is_in_transaction():
        await admin.execute("rollback")


async def test_a_notification_requeued_while_the_prune_waits_on_it_is_kept(admin, api_db, worker_db):
    owner, tenant = await owner_and_tenant(api_db)
    n_id = await admin.fetchval(
        "insert into alerts.notifications(tenant_id, user_id, channel, template, dedupe_key, severity, status,"
        " expires_at, updated_at) values ($1, $2, 'sms', 'test.n', $3, 'info', 'unknown', now(),"
        " now() - interval '100 days') returning id",
        tenant,
        owner,
        f"race-280-{digits(8)}",
    )
    try:
        await admin.execute("begin")
        await admin.execute(
            "update alerts.notifications set status = 'queued', not_before = now(), updated_at = now() where id = $1",
            n_id,
        )
        prune = asyncio.create_task(worker_db.call_one("alerts.job_prune", timedelta(days=7), 100_000))
        await waits_then_returns(admin, prune)
        assert await admin.fetchval("select status from alerts.notifications where id = $1", n_id) == "queued"
    finally:
        await settled(admin)
        await admin.execute("delete from alerts.notifications where id = $1", n_id)


async def test_a_settled_reservation_reopened_while_the_prune_waits_on_it_is_kept(admin, worker_db):
    key = f"race-280-reservation-{digits(8)}"
    await admin.execute(
        "insert into alerts.sms_reservations(key, day, class, estimate_cents, status, outcome, actual_cents,"
        " reserved_at, settled_at) values ($1, current_date - 100, 'notice', 5, 'settled', 'accepted', 5,"
        " now() - interval '100 days', now() - interval '100 days')",
        key,
    )
    try:
        await admin.execute("begin")
        await admin.execute(
            "update alerts.sms_reservations set day = current_date, status = 'open', outcome = null,"
            " actual_cents = null, reserved_at = now(), settled_at = null where key = $1",
            key,
        )
        prune = asyncio.create_task(worker_db.call_one("alerts.job_prune", timedelta(days=7), 100_000))
        await waits_then_returns(admin, prune)
        assert await admin.fetchval("select status from alerts.sms_reservations where key = $1", key) == "open"
    finally:
        await settled(admin)
        await admin.execute("delete from alerts.sms_reservations where key = $1", key)


async def test_a_scanner_retried_while_the_prune_waits_on_it_is_kept(admin, worker_db):
    imei = f"35999{digits(10)}"
    await admin.execute("select devices.note_rejected($1, 'race')", imei)
    await admin.execute(
        "update devices.rejected_connections set last_seen = now() - interval '40 days' where imei = $1", imei
    )
    try:
        await admin.execute("begin")
        await admin.execute("select devices.note_rejected($1, 'race')", imei)
        older_than = datetime.now(UTC) - timedelta(days=30)
        prune = asyncio.create_task(worker_db.call_value("devices.job_prune_rejected", older_than, 100_000))
        await waits_then_returns(admin, prune)
        assert await admin.fetchval("select count(*) from devices.rejected_connections where imei = $1", imei) == 1
    finally:
        await settled(admin)
        await admin.execute("delete from devices.rejected_connections where imei = $1", imei)
