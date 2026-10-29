from datetime import datetime, timedelta
from uuid import UUID

from rada.billing.models import Approval, ApprovalRule, ApprovalState, Movement
from rada.core.db import Db
from rada.core.records import from_row, from_rows


class Approvals:
    """The approval engine's staff surface. A request waits until enough staff other than the requester approve it;
    only the requester withdraws it. Lists show only the actions whose permission the actor holds. Rules are staff
    data: raising a control applies at once, lowering one waits for its approval and its delay."""

    def __init__(self, db: Db):
        self.db = db

    async def approvals_list(
        self,
        actor: UUID,
        state: ApprovalState = "pending",
        after_requested_at: datetime | None = None,
        after_id: UUID | None = None,
        limit: int = 50,
    ) -> list[Approval]:
        """Oldest first; the next page is after the last row's (requested_at, id)."""
        args = (actor, state, after_requested_at, after_id, limit)
        return from_rows(Approval, await self.db.call("billing.approvals_list", *args))

    async def approval_decide(
        self, actor: UUID, approval: UUID, approve: bool, reason: str | None, version: int
    ) -> Approval:
        """The approval ends `stale`, with its `stale_reason`, when the action's re-check fails at apply."""
        row = await self.db.call_one("billing.approval_decide", actor, approval, approve, reason, version)
        return from_row(Approval, row)

    async def approval_withdraw(self, actor: UUID, approval: UUID, reason: str, version: int) -> Approval:
        row = await self.db.call_one("billing.approval_withdraw", actor, approval, reason, version)
        return from_row(Approval, row)

    async def approval_rules_list(self, actor: UUID) -> list[ApprovalRule]:
        return from_rows(ApprovalRule, await self.db.call("billing.approval_rules_list", actor))

    async def approval_rule_set(
        self,
        actor: UUID,
        action: str,
        approvals_needed: int,
        above_cents: int,
        delay: timedelta,
        reason: str,
        version: int,
    ) -> Movement:
        args = (actor, action, approvals_needed, above_cents, delay, reason, version)
        return from_row(Movement, await self.db.call_one("billing.approval_rule_set", *args))
