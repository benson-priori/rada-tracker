"""The SMS that tells a technician the office approved their new phone, so they open the app on it and request a
sign-in code, and learn the old phone is signed out. The route sends it after the approval has committed, through the
notices gateway, so a failed or slow send never undoes the approval and never spends the reserve that keeps sign-in
working. Only an approval that changed something sends, and the idempotency key names the phone, so one approved
phone gets one text."""

import logging
from uuid import UUID

from rada.adapters.sms.wording import Wordings
from rada.identity.delivery import Outcome, deliver
from rada.identity.ports import SmsSender
from rada.identity.store import IdentityStore

log = logging.getLogger("rada.identity.phone_approval")

WORDING = "identity.phone_approved"
PURPOSE = "phone_approved"


class PhoneApprovedNotice:
    def __init__(self, store: IdentityStore, sms: SmsSender, wordings: Wordings):
        self.store = store
        self.sms = sms
        self.wordings = wordings

    async def send(self, user_id: UUID, device_id: UUID) -> Outcome:
        """Texts the number the technician signs in with. A user who is gone, disabled or has no number is passed
        over, since a sign-in code could not reach them. The words are staff's, read at the send, else the approved
        seed. Never raises: the request it follows has already answered, so a failure is logged here or nowhere.
        Neither the number nor the text is logged."""
        subject = f"user:{user_id}"
        try:
            contact = await self.store.user_contact(user_id)
        except Exception:
            log.exception("phone_approved_contact_failed subject=%s device=%s", subject, device_id)
            return "failed"
        if contact is None or contact.phone is None or contact.status != "active":
            log.warning("phone_approved_not_sent subject=%s device=%s reason=no_active_number", subject, device_id)
            return "undeliverable"
        phone = contact.phone

        async def text():
            body = (await self.wordings.template(WORDING)).render({})
            return await self.sms.send(phone, body, f"{PURPOSE}:{device_id}")

        return await deliver(self.store, text, purpose=PURPOSE, subject=subject)
