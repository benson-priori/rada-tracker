import json
from datetime import timedelta
from typing import Any
from uuid import UUID

from rada.alerts.models import NOTICE_EXPIRY, Claimed, Enqueued, Outcome, Raised, Severity
from rada.core.db import Db
from rada.core.errors import Conflict
from rada.core.records import from_row, from_rows

LOST_CLAIM = "notification_state"


class Notices:
    """The `rada_worker` side of alerts: raise an alert (which fans out to the members who manage alerts), queue a
    notice, and the send protocol for each queued row: claim, `begin_send`, hand it to the gateway, `mark`."""

    def __init__(self, db: Db):
        self.db = db

    async def raise_alert(
        self,
        tenant: UUID,
        kind: str,
        severity: Severity,
        dedupe_key: str,
        title: str,
        body: str,
        *,
        vehicle: UUID | None = None,
        trip: UUID | None = None,
        payload: dict[str, Any] | None = None,
        notify: bool = True,
        expires_in: timedelta | None = None,
    ) -> Raised:
        """Idempotent on `dedupe_key`: raising it again counts an occurrence and notifies nobody. `kind` is at most
        34 characters, because the notice template is `alert.<kind>`; title and body must not carry a phone."""
        args = [tenant, kind, severity, dedupe_key, title, body, vehicle, trip, _json(payload or {}), notify]
        if expires_in is not None:
            args.append(expires_in)
        return from_row(Raised, await self.db.call_one("alerts.raise_alert", *args))

    async def notify_members(
        self,
        tenant: UUID,
        vehicle: UUID | None,
        permission: str,
        template: str,
        params: dict[str, Any],
        dedupe_key: str,
        *,
        severity: Severity = "info",
        expires_in: timedelta = NOTICE_EXPIRY,
        alert: UUID | None = None,
    ) -> int:
        """Queues one notice per member holding `permission` and allowed to see `vehicle`; returns how many."""
        return int(
            await self.db.call_value(
                "alerts.notify_members",
                tenant,
                vehicle,
                permission,
                template,
                _json(params),
                dedupe_key,
                severity,
                expires_in,
                alert,
            )
        )

    async def enqueue(
        self,
        tenant: UUID,
        user: UUID,
        template: str,
        params: dict[str, Any],
        dedupe_key: str,
        *,
        severity: Severity = "info",
        expires_in: timedelta = NOTICE_EXPIRY,
    ) -> Enqueued:
        args = (tenant, user, template, _json(params), dedupe_key, "sms", severity, expires_in)
        return from_row(Enqueued, await self.db.call_one("alerts.notification_enqueue", *args))

    async def claim(self, worker: str, *, limit: int, lease_seconds: int) -> list[Claimed]:
        """Up to `limit` rows are looked at; only those claimed come back, so a short batch does not mean the queue
        is empty."""
        rows = await self.db.call("alerts.notification_claim_batch", worker, limit, lease_seconds)
        return from_rows(Claimed, rows)

    async def begin_send(self, row: Claimed) -> bool:
        """True when this claim still holds the row and may send. False when it does not (the lease ran out, or the
        row was claimed again): skip it without sending, and the sweep requeues it. Any other failure raises."""
        try:
            await self.db.call_value("alerts.notification_begin_send", row.id, row.claim_token)
        except Conflict as e:
            if e.code == LOST_CLAIM:
                return False
            raise
        return True

    async def release(self, row: Claimed) -> bool:
        """Hands back a row this claim has not begun sending: it returns to the queue in its own place, with no
        attempt counted and no error recorded. False when the claim no longer holds it as queued (it was begun,
        marked or claimed again): leave it be. Any other failure raises."""
        try:
            await self.db.call_value("alerts.notification_release", row.id, row.claim_token)
        except Conflict as e:
            if e.code == LOST_CLAIM:
                return False
            raise
        return True

    async def mark(
        self,
        row: Claimed,
        outcome: Outcome,
        error: str | None = None,
        retry_after: int | None = None,
        *,
        provider: str | None = None,
        provider_ref: str | None = None,
    ) -> str:
        """Records what the send did and returns the row's new status. `error` is the adapter error's code and
        `retry_after` its `retry_after`, passed as they come: the adapters already keep it to 1..86400. On `sent`,
        `provider` (the gateway's name) and `provider_ref` (its id for the message) let a delivery report find the
        row; a send the provider gave no id for stores neither."""
        args = (row.id, row.claim_token, outcome, error, retry_after)
        if provider_ref:
            args += (provider, provider_ref)
        return str(await self.db.call_value("alerts.notification_mark", *args))

    async def push_token_disable(self, token: str, reason: str) -> bool:
        """Stops sending to a device token the push provider reported gone. True when a live token was disabled."""
        return bool(await self.db.call_value("identity.push_token_disable", token, reason))


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, separators=(",", ":"), allow_nan=False, default=str)
