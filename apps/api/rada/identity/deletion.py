"""A person's request to have their account deleted, and the office's queue of them. The database decides who may
ask, keeps one open request per person, revokes the asker's sessions and push tokens in the same transaction, and
completes or declines a request only for staff holding the customer permissions."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from rada.identity.actor import Actor

DeletionStatus = Literal["open", "completed", "declined"]
QUEUE_PAGE = 50
"""The most open requests one page of the office's queue lists, oldest first."""


@dataclass(frozen=True, slots=True)
class DeletionRequest:
    id: UUID
    status: DeletionStatus
    reason: str | None
    requested_at: datetime
    due_by: datetime


@dataclass(frozen=True, slots=True)
class DeletionOpened:
    request: DeletionRequest
    created: bool


@dataclass(frozen=True, slots=True)
class QueuedDeletion:
    id: UUID
    user_id: UUID
    kind: str
    name: str | None
    phone: str | None
    email: str | None
    reason: str | None
    requested_at: datetime
    due_by: datetime


@dataclass(frozen=True, slots=True)
class DeletionDecision:
    id: UUID
    status: DeletionStatus
    decided_at: datetime


class DeletionStore(Protocol):
    async def deletion_request_open(self, actor: UUID, reason: str | None) -> DeletionOpened: ...

    async def deletion_request_get(self, actor: UUID) -> DeletionRequest | None: ...

    async def deletion_requests_list(
        self, actor: UUID, after_requested_at: datetime | None, after_id: UUID | None, limit: int
    ) -> list[QueuedDeletion]: ...

    async def deletion_request_complete(self, actor: UUID, request_id: UUID) -> DeletionDecision: ...

    async def deletion_request_decline(self, actor: UUID, request_id: UUID, reason: str) -> DeletionDecision: ...


class AccountDeletion:
    def __init__(self, store: DeletionStore) -> None:
        self.store = store

    async def request(self, actor: Actor, reason: str | None) -> DeletionOpened:
        """Opens the caller's request, or returns the one already open with `created` false; either way every
        session and push token of theirs is revoked, the calling one included."""
        return await self.store.deletion_request_open(actor.user_id, reason)

    async def mine(self, actor: Actor) -> DeletionRequest | None:
        return await self.store.deletion_request_get(actor.user_id)

    async def queue(
        self, actor: Actor, after_requested_at: datetime | None, after_id: UUID | None, limit: int = QUEUE_PAGE
    ) -> list[QueuedDeletion]:
        return await self.store.deletion_requests_list(actor.user_id, after_requested_at, after_id, limit)

    async def complete(self, actor: Actor, request_id: UUID) -> DeletionDecision:
        return await self.store.deletion_request_complete(actor.user_id, request_id)

    async def decline(self, actor: Actor, request_id: UUID, reason: str) -> DeletionDecision:
        return await self.store.deletion_request_decline(actor.user_id, request_id, reason)
