"""A fleet's money, from inside the fleet (`X-Rada-Tenant` picks which): the day's reckoning (hesabu), the M-Pesa
payments nobody could place and placing one by hand, and the cash a vehicle handed in. The procedures decide
membership, the vehicle scope and the package, and they refuse a vehicle-scoped member the unplaced money before any
lookup, so the answer says nothing about which payments exist."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from rada.api.models_payments import (
    AssignIn,
    CashHandinIn,
    CashHandinOut,
    HesabuOut,
    HesabuRowOut,
    PaymentOut,
    PaymentsOut,
)
from rada.api.paging import Offset, PlateSearch, search
from rada.api.security.deps import current_actor, rate_limited, requires, tenant_scope
from rada.api.services import Services, services
from rada.core.opday import operating_day
from rada.identity.actor import Actor

router = APIRouter(prefix="/payments", tags=["payments"], dependencies=[Depends(rate_limited("api"))])
PAGE_MAX = 500
"""`payments.unmatched_list` and `payments.hesabu` cap at this too; the bound here puts it in the schema."""
Limit = Annotated[int, Query(ge=1, le=PAGE_MAX)]
PaymentSearch = search(32, "Any part of the M-Pesa code, the account reference or the plate, any case.")
DAY = "An operating day, 03:00 to 03:00 Nairobi."
CASH = "/vehicles/{vehicle_id}/cash-handin"


@router.get("/hesabu", response_model=HesabuOut, dependencies=[Depends(requires("payments_view"))])
async def hesabu(
    day: Annotated[date | None, Query(description=f"{DAY} The current one when left out.")] = None,
    q: PlateSearch = None,
    limit: Limit = 100,
    offset: Offset = 0,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> HesabuOut:
    """One page, one row per vehicle in the member's scope, by plate, with how many vehicles there are in all; a
    vehicle with no published expectation shows zero expected, never an estimate."""
    day = day or operating_day(svc.clock.now())
    rows = await svc.payments.hesabu(actor.user_id, tenant, day, limit, offset, q)
    total = await svc.payments.hesabu_count(actor.user_id, tenant, day, q)
    return HesabuOut(day=day, items=[HesabuRowOut.of(h) for h in rows], total=total)


@router.get("/unmatched", response_model=PaymentsOut, dependencies=[Depends(requires("payments_assign"))])
async def unmatched(
    q: PaymentSearch = None,
    limit: Limit = 100,
    offset: Offset = 0,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> PaymentsOut:
    """One page, with how many there are in all."""
    found = await svc.payments.unmatched_list(actor.user_id, tenant, limit, offset, q)
    total = await svc.payments.unmatched_count(actor.user_id, tenant, q)
    return PaymentsOut(items=[PaymentOut.of(p) for p in found], total=total)


@router.post("/{payment_id}/assign", response_model=PaymentOut, dependencies=[Depends(requires("payments_assign"))])
async def assign(
    payment_id: UUID,
    body: AssignIn,
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> PaymentOut:
    """Refused (409 `payment_time_outside_trip`) when the vehicle was not on that trip at the payment's time. The
    payment becomes `assigned`, never `matched`, so a report keeps what was measured apart from what was stated."""
    found = await svc.payments.assign_unmatched(actor.user_id, tenant, payment_id, body.trip_id, body.reason)
    return PaymentOut.of(found)


@router.get(CASH, response_model=CashHandinOut | None, dependencies=[Depends(requires("payments_view"))])
async def cash_handin_get(
    vehicle_id: UUID,
    day: Annotated[date, Query(description=DAY)],
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> CashHandinOut | None:
    """`null` when nothing is recorded for that day; its `version` is what a correction states."""
    found = await svc.payments.cash_handin_get(actor.user_id, tenant, vehicle_id, day)
    return None if found is None else CashHandinOut.of(found)


@router.put(CASH, response_model=CashHandinOut, dependencies=[Depends(requires("cash_record"))])
async def cash_handin_set(
    vehicle_id: UUID,
    body: CashHandinIn,
    day: Annotated[date, Query(description=f"{DAY} Within the last 31 days.")],
    actor: Actor = Depends(current_actor),
    tenant: UUID = Depends(tenant_scope),
    svc: Services = Depends(services),
) -> CashHandinOut:
    """Replaces the day's hand-in. A stale `version`, or `null` where one exists, is 409 `cash_handin_version` and
    changes nothing: read again and show the person the current figure. A retry of a write that landed is 409 too."""
    found = await svc.payments.cash_handin_set(
        actor.user_id, tenant, vehicle_id, day, body.amount_cents, note=body.note, expected_version=body.version
    )
    return CashHandinOut.of(found)
