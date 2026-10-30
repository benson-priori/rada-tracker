"""Payments wrappers against the real procedures: a body is stored before it is judged, a parsed payment for an
unknown till lands on the staff list rather than vanishing, one for a known till waits for its trip but already
counts as the vehicle's money in the day's reckoning, and the invariants read back typed. The matching rules are
pgTAP's (`db/tests/payments`)."""

from datetime import UTC, datetime, timedelta

import pytest

from rada.adapters.payments import PaymentMessage
from rada.core.errors import Conflict
from rada.fleet.models import Till
from rada.fleet.store import FleetStore
from rada.payments.inbox import PaymentsInbox
from rada.payments.jobs import PaymentsJobs
from rada.payments.store import PaymentsStore
from tests.fleet.test_fleet_pg import BOOTSTRAP, digits, owner_and_tenant


def message(trans_id: str, shortcode: str, cents: int = 10000) -> PaymentMessage:
    return PaymentMessage(
        trans_id=trans_id,
        amount_cents=cents,
        trans_time_utc=datetime.now(UTC) + timedelta(seconds=1),
        shortcode=shortcode,
        account_ref="",
        msisdn_masked="2547****5678",
        payer_name="TEST PAYER",
        raw={},
        kind="till",
    )


async def test_inbox_to_payment_round_trip(api_db, worker_db, admin):
    owner, tenant = await owner_and_tenant(api_db)
    fleet = FleetStore(api_db)
    vehicle = await fleet.vehicle_create(owner, tenant, f"kd{digits(3)}p")
    till = digits(7)
    await fleet.vehicle_set_payment_target(owner, tenant, vehicle.id, Till(till))

    inbox = PaymentsInbox(api_db)
    stray_id, known_id = f"TX{digits(8)}", f"TX{digits(8)}"
    stray = await inbox.append("daraja_c2b", b'{"TransID": "stray"}', {"Authorization": "Basic x"}, "196.201.214.200")
    known = await inbox.append("daraja_c2b", b'{"TransID": "known"}')
    await inbox.mark_parsed(stray, message(stray_id, digits(6)))
    await inbox.mark_parsed(known, message(known_id, till, 5000))
    with pytest.raises(Conflict) as again:
        await inbox.mark_parsed(known, message(known_id, till, 9000))
    assert again.value.code == "inbox_state"
    junk = await inbox.append("daraja_c2b", b"\xff not json")
    await inbox.mark_unparseable(junk, "not_json")

    rejected_id = f"TX{digits(8)}"
    unrelated = await inbox.append("daraja_c2b", b'{"TransID": "invalid-amount"}')
    await inbox.mark_parsed(unrelated, message(rejected_id, digits(6), 0))

    run = await PaymentsJobs(worker_db).process_inbox(limit=1000)
    # The worker drains a shared inbox, including records made by other tests.
    assert run.pending >= 1 and run.unmatched >= 1 and run.rejected >= 1
    states = await admin.fetch(
        "select trans_id, state from payments.payments where trans_id = any($1::text[])",
        [stray_id, known_id, rejected_id],
    )
    assert {row["trans_id"]: row["state"] for row in states} == {
        stray_id: "unmatched",
        known_id: "pending",
        rejected_id: "rejected",
    }
    assert await admin.fetchval("select status from payments.inbox where id = $1", junk) == "unparseable"

    unmatched = {p.trans_id: p for p in await PaymentsStore(api_db).unmatched_list(BOOTSTRAP)}
    assert unmatched[stray_id].tenant_id is None and unmatched[stray_id].amount_cents == 10000
    assert known_id not in unmatched

    (row,) = await PaymentsStore(api_db).hesabu(owner, tenant, vehicle.created_at.date())
    assert (row.vehicle_id, row.trips, row.mpesa_cents) == (vehicle.id, 0, 5000)

    names = {i.name for i in await PaymentsJobs(worker_db).invariants()}
    assert {
        "inbox_accounted",
        "trans_ids_match",
        "trip_totals",
        "vehicle_day_totals",
        "inbox_stuck",
        "pending_overdue",
    } <= names
