"""A person asks, from the owner app or Rada Fundi, to have their account deleted. Opening the request revokes every
session and push token of theirs in the same transaction, the calling one included, so the app signs out after a
`200`. The office completes or declines it under `/staff/deletion-requests`. Staff accounts cannot ask here
(`403 not_mobile_user`)."""

from fastapi import APIRouter, Depends, Request

from rada.api.models_deletion import DeletionRequest, DeletionRequestIn, DeletionRequestOpened, MyDeletionRequest
from rada.api.security.deps import current_actor, rate_limited, requires_step_up, runtime
from rada.identity.actor import Actor

router = APIRouter(prefix="/me/deletion-request", tags=["account"], dependencies=[Depends(rate_limited("api"))])


@router.post(
    "",
    response_model=DeletionRequestOpened,
    dependencies=[Depends(rate_limited("deletion_request")), Depends(requires_step_up)],
)
async def request_deletion(
    body: DeletionRequestIn, request: Request, actor: Actor = Depends(current_actor)
) -> DeletionRequestOpened:
    """Needs a fresh step-up. A repeat while a request is open answers the same request with `created: false`."""
    opened = await runtime(request).identity.deletion.request(actor, body.reason)
    return DeletionRequestOpened(request=DeletionRequest.of(opened.request), created=opened.created)


@router.get("", response_model=MyDeletionRequest)
async def my_deletion_request(request: Request, actor: Actor = Depends(current_actor)) -> MyDeletionRequest:
    """The caller's open request, or null."""
    found = await runtime(request).identity.deletion.mine(actor)
    return MyDeletionRequest(request=DeletionRequest.of(found) if found else None)
