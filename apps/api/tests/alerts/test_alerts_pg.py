"""Alerts wrappers against the real procedures: an alert raised twice is one incident that notified its owner once,
the notice goes through claim, begin_send and mark, then the owner acknowledges and resolves it. An alert resolved
before its claim sends nothing. The rules (quiet hours, caps, budget, the sweep) are pgTAP's (`db/tests/alerts`)."""

from dataclasses import replace
from uuid import uuid4

from rada.alerts.models import AlertFilter
from rada.alerts.notices import Notices
from rada.alerts.store import AlertsStore
from rada.fleet.store import FleetStore
from tests.fleet.test_fleet_pg import digits, owner_and_tenant


async def test_an_alert_is_one_incident_its_owner_is_told_of_once_and_can_close(api_db, worker_db):
    owner, tenant = await owner_and_tenant(api_db)
    vehicle = await FleetStore(api_db).vehicle_create(owner, tenant, f"kd{digits(3)}a")
    notices, store = Notices(worker_db), AlertsStore(api_db)
    key = f"no_payment:test:{uuid4().hex[:8]}"

    first = await notices.raise_alert(
        tenant, "no_payment", "critical", key, "No payment", "A run ended with no fare", vehicle=vehicle.id
    )
    again = await notices.raise_alert(
        tenant, "no_payment", "critical", key, "No payment", "A run ended with no fare", vehicle=vehicle.id
    )
    assert (first.is_new, first.notifications) == (True, 1)
    assert (again.alert_id, again.is_new, again.notifications) == (first.alert_id, False, 0)

    [listed] = await store.list_for_tenant(owner, tenant, AlertFilter(vehicle=vehicle.id))
    assert (listed.id, listed.occurrences, listed.status, listed.plate) == (first.alert_id, 2, "open", vehicle.plate)

    worker = f"test-{uuid4().hex[:8]}"
    mine = [c for c in await notices.claim(worker, limit=500, lease_seconds=60) if c.tenant_id == tenant]
    assert [c.template for c in mine] == ["alert.no_payment"]
    (notice,) = mine
    assert notice.destination.startswith("+2547") and notice.idempotency_key == f"ntf:{notice.id}"
    assert notice.params["alert_id"] == str(first.alert_id)
    assert await notices.begin_send(notice) is True
    assert await notices.begin_send(replace(notice, claim_token=notice.claim_token + 1)) is False
    assert await notices.mark(notice, "sent") == "sent"

    [sent] = [n for n in await store.notifications_list(owner, tenant) if n.id == notice.id]
    assert (sent.status, sent.attempts, sent.alert_id) == ("sent", 1, first.alert_id)

    assert (await store.acknowledge(owner, tenant, first.alert_id)).status == "acknowledged"
    resolved = await store.resolve(owner, tenant, first.alert_id, "paid in cash at the stage")
    assert (resolved.status, resolved.resolved_by, resolved.resolution_note) == (
        "resolved",
        owner,
        "paid in cash at the stage",
    )


async def test_a_resolved_alert_sends_nothing_and_an_acknowledged_critical_one_still_goes_out(api_db, worker_db):
    owner, tenant = await owner_and_tenant(api_db)
    vehicle = await FleetStore(api_db).vehicle_create(owner, tenant, f"kd{digits(3)}a")
    notices, store = Notices(worker_db), AlertsStore(api_db)
    acked, closed = [
        await notices.raise_alert(
            tenant, "no_payment", "critical", f"{name}:test:{uuid4().hex[:8]}", "No payment", "t", vehicle=vehicle.id
        )
        for name in ("acked", "closed")
    ]
    await store.acknowledge(owner, tenant, acked.alert_id)
    await store.resolve(owner, tenant, closed.alert_id, "paid in cash at the stage")

    worker = f"test-{uuid4().hex[:8]}"
    mine = [c for c in await notices.claim(worker, limit=500, lease_seconds=60) if c.tenant_id == tenant]
    assert [c.params["alert_id"] for c in mine] == [str(acked.alert_id)]
    [failed] = [n for n in await store.notifications_list(owner, tenant) if n.alert_id == closed.alert_id]
    assert (failed.status, failed.last_error, failed.attempts) == ("failed", "alert_resolved", 0)


async def test_a_notice_released_before_its_send_goes_back_to_the_queue_unattempted(api_db, worker_db):
    owner, tenant = await owner_and_tenant(api_db)
    vehicle = await FleetStore(api_db).vehicle_create(owner, tenant, f"kd{digits(3)}a")
    notices, store = Notices(worker_db), AlertsStore(api_db)
    await notices.raise_alert(
        tenant, "no_payment", "critical", f"no_payment:test:{uuid4().hex[:8]}", "No payment", "t", vehicle=vehicle.id
    )
    worker = f"test-{uuid4().hex[:8]}"

    (notice,) = [c for c in await notices.claim(worker, limit=500, lease_seconds=60) if c.tenant_id == tenant]
    assert await notices.release(notice) is True
    assert await notices.release(notice) is True
    [queued] = [n for n in await store.notifications_list(owner, tenant) if n.id == notice.id]
    assert (queued.status, queued.attempts) == ("queued", 0)

    (again,) = [c for c in await notices.claim(worker, limit=500, lease_seconds=60) if c.tenant_id == tenant]
    assert again.id == notice.id
    assert await notices.begin_send(again) is True
    assert await notices.release(again) is False
    assert await notices.mark(again, "sent") == "sent"
