"""The old-number notice: when a user changes the phone they sign in with, the number it replaced is told, so an owner
whose account was taken over hears of it on the phone they still hold.

It is sent straight through the metered security gateway, which may use the notice share's reserve, not as a
notification row: a row goes to the user's current number, which is the one this notice must not rely on."""

import logging
from datetime import timedelta
from uuid import UUID

from rada.adapters.sms import SmsGateway
from rada.adapters.sms.port import SmsTemporary
from rada.adapters.sms.wording import Wordings
from rada.core.outbox import Event, Handler, retryable
from rada.identity.jobs import IdentityJobs
from rada.identity.phones import phone_last3

log = logging.getLogger("rada.worker.phone_notice")

CONSUMER = "worker.phone_notice"
PHONE_CHANGED = "identity.phone_changed"
WORDING = "identity.phone_changed"
SAME_CHANGE = timedelta(minutes=1)
"""240 appends the event in the transaction that completes the change, so the two times agree to well within this."""


def held_back(exc: BaseException) -> bool:
    """A temporary SMS failure (the provider away, the day's notice budget spent) holds the stream until it passes,
    instead of using up the event's attempts: a missing notice is the harm, a late one is not."""
    return retryable(exc) or isinstance(exc, SmsTemporary)


class OldNumberNotice:
    """Handles `identity.phone_changed`. At-least-once, as `identity.phone_change_notice` says: a repeat after a send
    whose ack was lost sends again, to a number that is no longer the user's, which is harmless. A user with no change
    on file is passed over. Neither number is logged. The words are staff's, read at each send, and fall back to the
    approved seed."""

    def __init__(self, identity: IdentityJobs, sms: SmsGateway, wordings: Wordings):
        self.identity = identity
        self.sms = sms
        self.wordings = wordings

    @property
    def handlers(self) -> dict[str, Handler]:
        return {PHONE_CHANGED: self.phone_changed}

    async def phone_changed(self, event: Event) -> None:
        user = UUID(event.payload["user_id"])
        notice = await self.identity.phone_change_notice(user)
        if notice is None:
            log.warning(
                "no phone change on file; nothing to notify",
                extra={"event": "phone_notice.none", "event_id": event.id, "user": str(user)},
            )
            return
        if notice.completed_at - event.created_at > SAME_CHANGE:
            log.warning(
                "a later phone change is on file; only its old number is told",
                extra={"event": "phone_notice.later_change", "event_id": event.id, "user": str(user)},
            )
        template = await self.wordings.template(WORDING)
        body = template.render({"new_last3": phone_last3(notice.new_phone)})
        await self.sms.send(notice.old_phone, body, f"phone_changed:{event.id}")
        log.info("old number told", extra={"event": "phone_notice.sent", "event_id": event.id, "user": str(user)})
