"""Ownership transfer from inside a fleet. The owner (`X-Rada-Tenant` picks which) starts a transfer by the new
owner's phone, lists their fleet's transfers and cancels an open one; the incoming owner sees the transfers
addressed to them, accepts or declines, from any signed-in account with no fleet of their own yet. Staff confirm
the identity check on their own routes (`staff.py`). Every path id is checked inside the actor's relationship by
the procedures, so a transfer the actor is not party to answers as if it did not exist."""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from rada.api.models import TransferOut, TransfersOut, TransferStartedOut, TransferStartIn
from rada.api.security.deps import (
    current_actor,
    rate_limited,
    requires,
    requires_no_cooling,
    requires_step_up,
    tenant_scope,
)
from rada.api.services import Services, services
from rada.api.sms_wait import SmsWait
from rada.identity.actor import Actor

log = logging.getLogger("rada.api.ownership")
router = APIRouter(tags=["ownership"])
OFFER_SMS = SmsWait(log, "transfer_sms_failed")
"""A start answered `pending` still sends, so a retry does not replace a transfer whose SMS is on its way."""
START = [
    Depends(rate_limited("transfer_start")),
    Depends(requires("ownership_transfer")),
    Depends(requires_step_up),
    Depends(requires_no_cooling),
]


@router.get(
    "/fleet/ownership-transfers",
    response_model=TransfersOut,
    dependencies=[Depends(rate_limited("api")), Depends(requires("ownership_transfer"))],
)
async def transfers_list(
    actor: Actor = Depends(current_actor), tenant: UUID = Depends(tenant_scope), svc: Services = Depends(services)
) -> TransfersOut:
    """Newest first. The owner sees the new owner's number, never any other."""
    found = await svc.tenancy.ownership_transfers_list(actor.user_id, tenant)
    return TransfersOut(items=[TransferOut.of(t, viewer="owner") for t in found])


@router.post("/fleet/ownership-transfers", status_code=201, response_model=TransferStartedOut, dependencies=START)
async def transfer_start(
    body: TransferStartIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> TransferStartedOut:
    """The transfer commits before its SMS goes; the answer says how the target's SMS went. The incoming owner is
    invited to sign in and the owner's own phone gets a notice."""
    result = await svc.transfers.start(actor, body.phone)
    sms = await OFFER_SMS.status(result.send(), transfer=result.transfer.id)
    return TransferStartedOut(transfer=TransferOut.of(result.transfer, viewer="owner"), sms=sms)


@router.delete(
    "/fleet/ownership-transfers/{transfer_id}",
    status_code=204,
    dependencies=[Depends(rate_limited("api")), Depends(requires("ownership_transfer"))],
)
async def transfer_cancel(
    transfer_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> Response:
    """A transfer the owner is not party to answers 404 `transfer_not_found`; cancelling a closed one is a no-op."""
    await svc.tenancy.ownership_transfer_cancel(actor.user_id, transfer_id)
    return Response(status_code=204)


@router.get("/me/ownership-transfers", response_model=TransfersOut, dependencies=[Depends(rate_limited("api"))])
async def my_transfers(actor: Actor = Depends(current_actor), svc: Services = Depends(services)) -> TransfersOut:
    """The open transfers addressed to the signed-in user, newest first; works with no fleet of their own yet."""
    found = await svc.tenancy.ownership_transfers_for_me(actor.user_id)
    return TransfersOut(items=[TransferOut.of(t, viewer="target") for t in found])


@router.post(
    "/me/ownership-transfers/{transfer_id}/accept",
    response_model=TransferOut,
    dependencies=[Depends(rate_limited("api")), Depends(requires_step_up)],
)
async def my_transfer_accept(
    transfer_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> TransferOut:
    """The incoming owner accepts; it completes if staff already confirmed. 404 unless addressed to them."""
    transfer = await svc.transfers.accept(actor.user_id, transfer_id)
    return TransferOut.of(transfer, viewer="target")


@router.delete("/me/ownership-transfers/{transfer_id}", status_code=204, dependencies=[Depends(rate_limited("api"))])
async def my_transfer_decline(
    transfer_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> Response:
    """The incoming owner declines (cancels). 404 unless addressed to them; declining a closed one is a no-op."""
    await svc.tenancy.ownership_transfer_cancel(actor.user_id, transfer_id)
    return Response(status_code=204)
