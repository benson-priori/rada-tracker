"""Request and response shapes of account deletion: a person's own request from the owner app or Rada Fundi, and the
office's queue of open requests with its complete and decline answers."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from rada.api.security.models import ResponseModel, StrictModel
from rada.identity.deletion import DeletionDecision, DeletionRequest as Request, QueuedDeletion

Reason = Annotated[str, Field(min_length=1, max_length=200)]
DeletionStatus = Literal["open", "completed", "declined"]


class DeletionRequestIn(StrictModel):
    reason: Reason | None = None
    """Why the person is leaving, in their own words; leave the key out rather than sending it blank."""


class DeletionRequest(ResponseModel):
    id: UUID
    status: DeletionStatus
    reason: str | None
    requested_at: datetime
    due_by: datetime
    """When the office will have finished: thirty days after `requested_at`."""

    @classmethod
    def of(cls, r: Request) -> "DeletionRequest":
        return cls(id=r.id, status=r.status, reason=r.reason, requested_at=r.requested_at, due_by=r.due_by)


class DeletionRequestOpened(ResponseModel):
    request: DeletionRequest
    created: bool
    """False when a request was already open; it is returned unchanged and no second one is made."""


class MyDeletionRequest(ResponseModel):
    request: DeletionRequest | None


class DeletionQueueItem(ResponseModel):
    id: UUID
    user_id: UUID
    kind: str
    name: str | None
    phone: str | None
    email: str | None
    reason: str | None
    requested_at: datetime
    due_by: datetime

    @classmethod
    def of(cls, q: QueuedDeletion) -> "DeletionQueueItem":
        return cls(
            id=q.id,
            user_id=q.user_id,
            kind=q.kind,
            name=q.name,
            phone=q.phone,
            email=q.email,
            reason=q.reason,
            requested_at=q.requested_at,
            due_by=q.due_by,
        )


class DeletionCursor(ResponseModel):
    requested_at: datetime
    id: UUID


class DeletionQueue(ResponseModel):
    items: list[DeletionQueueItem]
    next: DeletionCursor | None
    """Pass its two fields as `after_requested_at` and `after_id` for the next page; null on the last page."""


class DeletionDecisionIn(StrictModel):
    reason: Reason


class DeletionDecisionOut(ResponseModel):
    id: UUID
    status: DeletionStatus
    decided_at: datetime

    @classmethod
    def of(cls, d: DeletionDecision) -> "DeletionDecisionOut":
        return cls(id=d.id, status=d.status, decided_at=d.decided_at)
