"""The approval engine's races against the real billing tables, which pgTAP cannot show in one session (spec 11,
"Races"). A held receipt has no account to lock, so two refunds by one requester meet only at the day sum's advisory
lock (SEC-34). Two approvers of one request meet at the approval row, so the request is decided and applied once."""

import asyncio
import time
from uuid import UUID, uuid4

import asyncpg

from tests.conftest import _dsn_for

BOUND_CENTS = 250_000
LOCK_WAIT_S = 5.0


async def test_a_refund_of_a_held_receipt_counts_a_refund_committed_while_it_waited_for_the_lock(db_ready, admin):
    assert await _rule(admin, "refund") == (1, BOUND_CENTS), "the seeded refund rule"
    await _staff_context(admin, local=False)
    (super_,) = await _staff(admin, "super", 1)
    requester, _approver = await _staff(admin, "finance", 2)
    shortcode = str(4_000_000 + uuid4().int % 1_000_000)
    await admin.execute("select core.collection_shortcode_add($1, $2, 'paybill', 'Main')", super_, shortcode)
    first = await _held(admin, shortcode, 150_000)
    second = await _held(admin, shortcode, 150_000)
    a = await asyncpg.connect(_dsn_for("rada_api", db_ready))
    b = await asyncpg.connect(_dsn_for("rada_api", db_ready))
    try:
        tx_a, tx_b = a.transaction(), b.transaction()
        await tx_a.start()
        alone = await _refund(a, requester, first, 150_000)
        await tx_b.start()
        later = asyncio.create_task(_refund(b, requester, second, 150_000))
        blocked = await _blocked_behind(admin, b, a, later)
        await tx_a.commit()
        waits = await later
        await tx_b.commit()
    finally:
        await a.close()
        await b.close()
    row = await admin.fetchrow("select needed, state from billing.approvals where id = $1", waits)
    assert (alone, blocked, waits is not None) == (None, True, True)
    assert (row["needed"], row["state"]) == (1, "pending")


async def test_two_approvers_deciding_one_request_at_once_apply_it_once(db_ready, admin):
    assert await _rule(admin, "receipt_record") == (1, BOUND_CENTS), "the seeded cash rule"
    await _staff_context(admin, local=False)
    requester, first, second = await _staff(admin, "finance", 3)
    tenant = await _tenant(admin)
    request = await admin.fetchval(
        "select approval_id from billing.receipt_record($1, $2, 'cash', $3, $4, billing.day_of(now()), null)",
        requester,
        tenant,
        f"RACE-{uuid4().hex[:8]}",
        BOUND_CENTS + 50_000,
    )
    version = await admin.fetchval("select version from billing.approvals where id = $1", request)
    a = await asyncpg.connect(_dsn_for("rada_api", db_ready))
    b = await asyncpg.connect(_dsn_for("rada_api", db_ready))
    try:
        tx_a, tx_b = a.transaction(), b.transaction()
        await tx_a.start()
        decided = await _approve(a, first, request, version)
        await tx_b.start()
        late = asyncio.create_task(_approve(b, second, request, version))
        blocked = await _blocked_behind(admin, b, a, late)
        await tx_a.commit()
        try:
            refused = await late
        except asyncpg.PostgresError as e:
            refused = (e.sqlstate, e.hint)
        await tx_b.rollback()
    finally:
        await a.close()
        await b.close()
    once = await admin.fetchrow(
        "select a.state || ' ' || r.state as states,"
        " (select count(*) from billing.approval_votes v where v.approval_id = a.id) as votes,"
        " (select count(*) from audit.log l where l.what = 'billing.approval_decided'"
        "  and l.meta ->> 'approval' = a.id::text) as decisions"
        " from billing.approvals a join billing.receipts r on a.subject = 'receipt:' || r.id where a.id = $1",
        request,
    )
    assert (decided, blocked, refused) == ("applied", True, ("RD409", "approval_state"))
    assert (once["states"], once["votes"], once["decisions"]) == ("applied active", 1, 1)


async def _rule(admin: asyncpg.Connection, action: str) -> tuple[int, int]:
    """The rule in force: the database is shared and tests commit, so a changed rule fails here, not as a race."""
    row = await admin.fetchrow("select approvals_needed, above_cents from billing.rule_at($1, now())", action)
    return row["approvals_needed"], row["above_cents"]


async def _staff_context(con: asyncpg.Connection, local: bool = True) -> None:
    await con.execute("select set_config('app.bypass_rls', 'on', $1)", local)


async def _staff(admin: asyncpg.Connection, role: str, count: int) -> list[UUID]:
    return [
        await admin.fetchval(
            "insert into identity.users(kind, email, name, staff_role, trusted_from)"
            " values ('staff', $1, 'race staff', $2, now() - interval '73 hours') returning id",
            f"race{uuid4().hex[:12]}@tap.invalid",
            role,
        )
        for _ in range(count)
    ]


async def _tenant(admin: asyncpg.Connection) -> UUID:
    tenant = await admin.fetchval(
        "insert into tenancy.tenants(kind, name) values ('sacco', $1) returning id", f"race {uuid4().hex[:8]}"
    )
    prefix = str(20_000 + uuid4().int % 70_000)
    await admin.execute(
        "insert into billing.accounts(tenant_id, account_no, next_starts_on)"
        " values ($1, $2 || billing.damm_digit($2), billing.day_of(now()) + 1)",
        tenant,
        prefix,
    )
    return tenant


async def _held(admin: asyncpg.Connection, shortcode: str, amount_cents: int) -> UUID:
    """A paybill payment whose account text fails the check digit: held, with no tenant."""
    trans = f"RACE{uuid4().hex[:6].upper()}"
    inbox = await admin.fetchval("select payments.inbox_append('daraja_billing', $1)", b"{}")
    await admin.execute(
        "select payments.inbox_mark_parsed($1, $2, jsonb_build_object('amount_cents', $3::bigint,"
        " 'trans_time', now() - interval '1 minute', 'shortcode', $4::text, 'account_ref', '123450',"
        " 'payer_masked', '2547***001'))",
        inbox,
        trans,
        amount_cents,
        shortcode,
    )
    await admin.execute("select payments.job_process_inbox(100)")
    await admin.execute("select billing.job_apply_receipts(50)")
    return await admin.fetchval(
        "select r.id from billing.receipts r join payments.payments p on p.id = r.payment_id"
        " where p.trans_id = $1 and r.state = 'held' and r.tenant_id is null",
        trans,
    )


async def _refund(con: asyncpg.Connection, actor: UUID, receipt: UUID, amount_cents: int) -> UUID | None:
    await _staff_context(con)
    return await con.fetchval(
        "select approval_id from billing.refund_record($1, $2, $3, $4)",
        actor,
        receipt,
        amount_cents,
        f"RF{uuid4().hex[:10].upper()}",
    )


async def _approve(con: asyncpg.Connection, actor: UUID, request: UUID, version: int) -> str:
    await _staff_context(con)
    return await con.fetchval(
        "select (billing.approval_decide($1, $2, true, 'checked', $3)).state", actor, request, version
    )


async def _blocked_behind(
    admin: asyncpg.Connection, waiter: asyncpg.Connection, holder: asyncpg.Connection, call: asyncio.Task
) -> bool:
    """Whether the waiter's call is held by a lock of the holder's open transaction, which proves the two met."""
    deadline = time.monotonic() + LOCK_WAIT_S
    while not call.done() and time.monotonic() < deadline:
        if holder.get_server_pid() in await admin.fetchval("select pg_blocking_pids($1)", waiter.get_server_pid()):
            return True
        await asyncio.sleep(0.01)
    return False
