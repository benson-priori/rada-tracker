"""The office's queue of open account deletion requests, oldest first, and its two answers. Reading the queue needs
`customers_view`; completing or declining a request needs `customers_edit`, a fresh step-up and a fail-closed rate
class of its own. The database checks the permissions again, decides the request's state and audits each answer."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from rada.api.models_deletion import (
    DeletionCursor,
    DeletionDecisionIn,
    DeletionDecisionOut,
    DeletionQueue,
    DeletionQueueItem,
)
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, runtime
from rada.identity.actor import Actor
from rada.identity.deletion import QUEUE_PAGE

router = APIRouter(prefix="/staff/deletion-requests", tags=["staff"], dependencies=[Depends(rate_limited("api"))])
EDIT = [Depends(requires("customers_edit")), Depends(requires_step_up)]
COMPLETE = [Depends(rate_limited("deletion_complete")), *EDIT]
DECLINE = [Depends(rate_limited("deletion_decline")), *EDIT]


@router.get("", response_model=DeletionQueue, dependencies=[Depends(requires("customers_view"))])
async def deletion_queue(
    request: Request,
    after_requested_at: datetime | None = None,
    after_id: UUID | None = None,
    actor: Actor = Depends(current_actor),
) -> DeletionQueue:
    """At most `QUEUE_PAGE` open requests per page, keyset paged on `(requested_at, id)`: pass `next` back for the
    following page."""
    found = await runtime(request).identity.deletion.queue(actor, after_requested_at, after_id, QUEUE_PAGE)
    last = found[-1] if len(found) == QUEUE_PAGE else None
    return DeletionQueue(
        items=[DeletionQueueItem.of(q) for q in found],
        next=DeletionCursor(requested_at=last.requested_at, id=last.id) if last else None,
    )


@router.post("/{request_id}/complete", response_model=DeletionDecisionOut, dependencies=COMPLETE)
async def complete_deletion(
    request_id: UUID, request: Request, actor: Actor = Depends(current_actor)
) -> DeletionDecisionOut:
    """`404 deletion_request_not_found`; `409 deletion_request_state` once it is no longer open."""
    return DeletionDecisionOut.of(await runtime(request).identity.deletion.complete(actor, request_id))


@router.post("/{request_id}/decline", response_model=DeletionDecisionOut, dependencies=DECLINE)
async def decline_deletion(
    request_id: UUID, body: DeletionDecisionIn, request: Request, actor: Actor = Depends(current_actor)
) -> DeletionDecisionOut:
    """Same answers as complete; the reason is kept with the request."""
    return DeletionDecisionOut.of(await runtime(request).identity.deletion.decline(actor, request_id, body.reason))
