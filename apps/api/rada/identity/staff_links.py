"""First passwords for staff, chosen by the staff user from an emailed link instead of typed on the host by an
administrator with `radactl staff password`.

A staff manager sends the link from the office, behind a step-up. The token is 256 random bits and lives only in the
email: the database keeps its sha256, and the link carries it in the fragment (`/set-password#<token>`), which browsers
never send to a server, so it stays out of access logs and Referer headers. A link works once, for 24 hours, and only
while the account still has no password; sending another voids the last. Checking or redeeming a link answers one way
for every failure, so a link cannot be used to learn whether it existed, was used, expired or was voided; the reason
goes to the log. Redeeming does not sign in: the office's sign-in, with its emailed code, comes next.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from rada.adapters.email import render_password_link_email
from rada.core.errors import Forbidden, Invalid, NotFound, StepUpRequired
from rada.identity.actor import Actor
from rada.identity.delivery import deliver_email
from rada.identity.errors import TooManyAttempts, Unavailable
from rada.identity.masking import mask_email
from rada.identity.ports import BreachedPasswordChecker, Clock, EmailSender
from rada.identity.staff import vetted_password_hash
from rada.identity.store import IdentityStore, StaffLinkHolder
from rada.identity.tokens import new_token, token_hash, token_kind

log = logging.getLogger("rada.identity.staff_links")

LINK_HOURS = 24
DAY, HOUR = 86400, 3600
SEND_PER_ACTOR_PER_DAY = 30
SEND_PER_USER_PER_HOUR = 5
REFUSED = "link_invalid"


@dataclass(frozen=True, slots=True)
class LinkSent:
    sent_to: str
    expires_at: datetime


class StaffPasswordLinks:
    def __init__(
        self,
        store: IdentityStore,
        email: EmailSender,
        clock: Clock,
        breach: BreachedPasswordChecker,
        office_app_url: str | None,
    ):
        self.store = store
        self.email = email
        self.clock = clock
        self.breach = breach
        self.office_app_url = office_app_url

    async def send(self, actor: Actor, user_id: UUID) -> LinkSent:
        """Emails a staff user without a password the link to choose one. Needs `staff_manage` and a fresh step-up;
        limited per sender each day and per staff user each hour, counting refused attempts too."""
        now = self.clock.now()
        if not actor.can("staff_manage"):
            raise Forbidden(code="permission_denied")
        if not actor.is_stepped_up(now):
            raise StepUpRequired()
        if self.office_app_url is None:
            raise Unavailable("RADA_OFFICE_APP_URL is not set", "office_app_url_unset")
        await self._limit(f"password_link_actor:{actor.user_id}", DAY, SEND_PER_ACTOR_PER_DAY)
        await self._limit(f"password_link_user:{user_id}", HOUR, SEND_PER_USER_PER_HOUR)
        token = new_token("pl")
        hashed = token_hash(token)
        expires_at = now + timedelta(hours=LINK_HOURS)
        to = await self.store.staff_password_link_issue(actor.user_id, user_id, hashed, expires_at)
        subject, text, html = render_password_link_email(
            f"{self.office_app_url}/set-password#{token}", name=to.name, ttl_hours=LINK_HOURS
        )
        key = f"staff_password_link:{hashed[:16]}"
        outcome = await deliver_email(
            self.store,
            lambda: self.email.send(to.email, subject, text, html, key),
            purpose="staff_password_link",
            subject=f"user:{user_id}",
        )
        if outcome == "undeliverable":
            raise Invalid(code="email_undeliverable")
        if outcome not in ("sent", "unknown"):
            raise Unavailable(code="email_unavailable")
        return LinkSent(mask_email(to.email), expires_at)

    async def check(self, token: str) -> StaffLinkHolder:
        """Whom an open link is for. The holder of the link already reads that inbox, so the address is shown whole:
        a password manager files the new password under it."""
        return await self._holder(token)

    async def redeem(self, token: str, password: str) -> UUID:
        """Sets the first password. A password the policy or the breach check refuses leaves the link open, so the
        person can choose another."""
        holder = await self._holder(token)
        hashed = await vetted_password_hash(self.breach, password, holder.email)
        try:
            return await self.store.staff_password_link_redeem(token_hash(token), hashed)
        except NotFound:
            log.warning("staff_password_link_refused reason=spent_meanwhile user=%s", holder.user_id)
            raise NotFound("", REFUSED) from None

    async def _holder(self, token: str) -> StaffLinkHolder:
        if not isinstance(token, str) or token_kind(token) != "pl":
            log.warning("staff_password_link_refused reason=malformed")
            raise NotFound("", REFUSED)
        try:
            return await self.store.staff_password_link_peek(token_hash(token))
        except NotFound:
            log.warning("staff_password_link_refused reason=not_open")
            raise NotFound("", REFUSED) from None

    async def _limit(self, key: str, window: int, limit: int) -> None:
        hit = await self.store.rate_limit_hit(key, window, limit)
        if not hit.allowed:
            raise TooManyAttempts(hit.retry_after)
