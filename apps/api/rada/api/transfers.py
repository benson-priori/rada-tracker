"""Ownership transfer with its SMS. The owner starts a transfer; the incoming owner is invited by SMS and the
owner's own phone gets a notice. When the transfer completes - by whichever of the acceptance and the staff
confirmation lands second - both parties are told it has moved. The procedure commits before any SMS goes, so a
failed or slow send never undoes the transfer, and the start answer reports only the target's SMS.

This composes the tenancy procedures with the identity SMS delivery and wording, which the domain-independence
rule keeps apart, so it lives in the api layer above both.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from rada.adapters.sms.wording import Wordings
from rada.core.errors import Forbidden
from rada.core.settings import Settings
from rada.identity.actor import Actor
from rada.identity.delivery import Outcome, deliver
from rada.identity.errors import Unavailable
from rada.identity.invites import FLEET_FALLBACK, FLEET_MAX, NAME_FALLBACK, NAME_MAX, sms_text
from rada.identity.ports import Clock, SmsSender
from rada.identity.store import IdentityStore
from rada.tenancy.models import Transfer
from rada.tenancy.store import TenancyStore

log = logging.getLogger("rada.api.transfers")

OFFER = "tenancy.transfer_offer"
STARTED_OWNER = "tenancy.transfer_started_owner"
COMPLETED = "tenancy.ownership_transferred"


@dataclass(frozen=True, slots=True)
class TransferSendResult:
    """`send` delivers the target's offer SMS (the owner's own notice goes independently); run it after the
    transfer has committed. It answers how the target's SMS went."""

    transfer: Transfer
    send: Callable[[], Awaitable[Outcome]]


class Transfers:
    def __init__(
        self,
        store: TenancyStore,
        guard: IdentityStore,
        sms: SmsSender,
        clock: Clock,
        settings: Settings,
        wordings: Wordings,
    ):
        self.store = store
        self.guard = guard
        self.sms = sms
        self.clock = clock
        self.web_app_url = settings.web_app_url
        self.wordings = wordings
        self._pending: set[asyncio.Task] = set()

    async def start(self, actor: Actor, phone: str) -> TransferSendResult:
        """Requires `ownership_transfer` in the actor's tenant; the caller asserts step-up and no cooling."""
        tenant = self._tenant(actor)
        if self.web_app_url is None:
            raise Unavailable("RADA_WEB_APP_URL is not set", "web_app_url_unset")
        transfer = await self.store.ownership_transfer_start_by_phone(actor.user_id, tenant, phone)
        offer = await self._render(
            OFFER,
            {
                "name": sms_text(transfer.from_name, NAME_MAX, NAME_FALLBACK),
                "fleet": sms_text(transfer.fleet_name, FLEET_MAX, FLEET_FALLBACK),
                "link": self.web_app_url,
            },
        )
        notice = await self._render(STARTED_OWNER, {"fleet": sms_text(transfer.fleet_name, FLEET_MAX, FLEET_FALLBACK)})

        async def send_now() -> Outcome:
            if transfer.from_phone is not None:
                self._background(
                    self._send(transfer.from_phone, notice, f"transfer:{transfer.id}:owner", "transfer_started"),
                    transfer.id,
                )
            if transfer.to_phone is None:
                return "undeliverable"
            return await self._send(transfer.to_phone, offer, f"transfer:{transfer.id}:offer", "transfer_offer")

        return TransferSendResult(transfer, send_now)

    async def accept(self, actor_id: UUID, transfer_id: UUID) -> Transfer:
        """The target accepts; the caller asserts step-up. On completion both parties are told, in the background."""
        transfer = await self.store.ownership_transfer_accept(actor_id, transfer_id)
        self._notify_if_completed(transfer)
        return transfer

    async def confirm(self, actor_id: UUID, transfer_id: UUID) -> Transfer:
        """Staff confirm the identity check; the caller asserts step-up. On completion both parties are told."""
        transfer = await self.store.ownership_transfer_confirm(actor_id, transfer_id)
        self._notify_if_completed(transfer)
        return transfer

    def _notify_if_completed(self, transfer: Transfer) -> None:
        if transfer.status == "completed":
            self._background(self._send_completion(transfer), transfer.id)

    async def _send_completion(self, transfer: Transfer) -> None:
        body = await self._render(
            COMPLETED,
            {
                "fleet": sms_text(transfer.fleet_name, FLEET_MAX, FLEET_FALLBACK),
                "new_owner": sms_text(transfer.to_name, NAME_MAX, NAME_FALLBACK),
            },
        )
        for who, phone in (("from", transfer.from_phone), ("to", transfer.to_phone)):
            if phone is not None:
                await self._send(phone, body, f"transfer:{transfer.id}:completed:{who}", "transfer_completed")

    async def _render(self, key: str, params: dict[str, object]) -> str:
        return (await self.wordings.template(key)).render(params)

    async def _send(self, phone: str, body: str, key: str, purpose: str) -> Outcome:
        return await deliver(self.guard, lambda: self.sms.send(phone, body, key), purpose=purpose, subject=key)

    def _background(self, coro: Awaitable[object], transfer_id: UUID) -> None:
        """A send with no request left to fail: its failure is logged here or nowhere."""
        task = asyncio.ensure_future(coro)
        self._pending.add(task)

        def _done(t: asyncio.Task) -> None:
            self._pending.discard(t)
            if not t.cancelled() and t.exception() is not None:
                log.error("transfer_sms_failed transfer=%s", transfer_id, exc_info=t.exception())

        task.add_done_callback(_done)

    @staticmethod
    def _tenant(actor: Actor) -> UUID:
        if actor.tenant_id is None or not actor.can("ownership_transfer"):
            raise Forbidden(code="permission_denied")
        return actor.tenant_id
