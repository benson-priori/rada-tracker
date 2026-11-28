"""Team invites: an owner invites a phone number into the fleet with a role, and the invitee joins by opening the
link and signing in with that number.

The token is 128 random bits and lives only in the SMS: the database keeps its sha256, and the link carries it in
the fragment (`/invite#<token>`), which browsers never send to a server, so it stays out of access logs and Referer
headers. Accepting answers one way for every failure, so a link cannot be used to learn whether an invite exists,
was used, expired, was meant for another phone or belongs to a suspended fleet; the real reason goes to the log.
"""

import logging
import re
import secrets
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from uuid import UUID

from rada.adapters.sms.port import GSM7_BASIC
from rada.adapters.sms.wording import Wordings
from rada.adapters.validation import lure, one_line
from rada.core.errors import Forbidden, Invalid, NotFound, StepUpRequired
from rada.core.settings import Settings
from rada.identity import policy
from rada.identity.actor import Actor, Membership, normalise_plate
from rada.identity.delivery import Outcome, deliver
from rada.identity.errors import TooManyAttempts, Unavailable
from rada.identity.ports import Clock, SmsSender
from rada.identity.store import IdentityStore, Invite, InviteStore
from rada.identity.tokens import token_hash

log = logging.getLogger("rada.identity.invites")

TOKEN_BYTES = 16
TOKEN = re.compile(r"[A-Za-z0-9_-]{22}")
INVITE_ROLES = ("manager", "viewer", "member")
WORDING = "identity.invite"
NAME_MAX = 30
FLEET_MAX = 30
ELLIPSIS = "..."
NAME_FALLBACK = "A fleet owner"
FLEET_FALLBACK = "a Rada fleet"
DAY, HOUR = 86400, 3600
SEND_PER_INVITER_PER_DAY = 30
SEND_PER_TENANT_PER_DAY = 20
ACCEPT_PER_USER_PER_HOUR = 10
REFUSED = "invite_not_found"


@dataclass(frozen=True, slots=True)
class InviteSendResult:
    """`send` delivers the SMS; run it after the invite has committed. The token is only inside `send`."""

    invite: Invite
    send: Callable[[], Awaitable[Outcome]]


def may_invite(actor: Actor, role: str, vehicle_scope: Iterable[str] | None) -> bool:
    """An invite never grants more than the inviter holds: the role's permissions within the inviter's, and the
    vehicles within the inviter's scope. Today only owners hold `team_manage`, so this holds by the role table; the
    check keeps it true if that table changes."""
    scope = None if vehicle_scope is None else frozenset(normalise_plate(p) for p in vehicle_scope)
    granted = policy.TENANT_ROLES[role] - (policy.UNSCOPED_ONLY if scope is not None else frozenset())
    if not granted <= actor.permissions:
        return False
    return actor.vehicle_scope is None or (scope is not None and scope <= actor.vehicle_scope)


def sms_text(raw: str | None, limit: int, fallback: str) -> str:
    """Outside text fit for the invite SMS: one line, GSM-7 only, at most `limit` characters. A name carrying a
    link or a phone number is a lure in a message Rada sends, so the neutral fallback goes out instead."""
    text = "".join(ch if ch in GSM7_BASIC else "?" for ch in one_line(raw))
    if not text or lure(text):
        return fallback
    if len(text) > limit:
        text = text[: limit - len(ELLIPSIS)].rstrip() + ELLIPSIS
    return text


class Invites:
    def __init__(
        self,
        invites: InviteStore,
        guard: IdentityStore,
        sms: SmsSender,
        clock: Clock,
        settings: Settings,
        wordings: Wordings,
    ):
        self.invites = invites
        self.guard = guard
        self.sms = sms
        self.clock = clock
        self.web_app_url = settings.web_app_url
        self.wordings = wordings

    async def create(
        self, actor: Actor, phone: str, role: str, vehicle_scope: list[str] | None = None
    ) -> InviteSendResult:
        """Requires `team_manage` in the actor's tenant and a fresh step-up. `vehicle_scope` None means every
        vehicle. Limited per inviter and per tenant each day, counting refused attempts too."""
        tenant = self._tenant(actor)
        if not actor.is_stepped_up(self.clock.now()):
            raise StepUpRequired()
        if role not in INVITE_ROLES:
            raise Invalid(code="role_invalid")
        if not may_invite(actor, role, vehicle_scope):
            raise Forbidden(code="role_above_inviter")
        if self.web_app_url is None:
            raise Unavailable("RADA_WEB_APP_URL is not set", "web_app_url_unset")
        await self._limit(f"invite_send_user:{actor.user_id}", DAY, SEND_PER_INVITER_PER_DAY)
        await self._limit(f"invite_send_tenant:{tenant}", DAY, SEND_PER_TENANT_PER_DAY)
        names = await self.invites.invite_names(actor.user_id, tenant)
        token = secrets.token_urlsafe(TOKEN_BYTES)
        template = await self.wordings.template(WORDING)
        body = template.render(
            {
                "name": sms_text(names.inviter, NAME_MAX, NAME_FALLBACK),
                "fleet": sms_text(names.fleet, FLEET_MAX, FLEET_FALLBACK),
                "role": role,
                "link": f"{self.web_app_url}/invite#{token}",
            }
        )
        invite = await self.invites.invite_create(actor.user_id, tenant, phone, role, vehicle_scope, token_hash(token))
        key = f"invite:{invite.id}"

        async def send_now() -> Outcome:
            return await deliver(
                self.guard, lambda: self.sms.send(invite.phone, body, key), purpose="invite", subject=key
            )

        return InviteSendResult(invite, send_now)

    async def accept(self, actor: Actor, token: str) -> Membership:
        """The signed-in invitee joins. Every refusal is `invite_not_found`; the reason is logged, never answered."""
        await self._limit(f"invite_accept_user:{actor.user_id}", HOUR, ACCEPT_PER_USER_PER_HOUR)
        if (
            not actor.has_kind("owner_user")
            or actor.kind in ("support_grant", "super_admin")
            or not isinstance(token, str)
            or not TOKEN.fullmatch(token)
        ):
            log.warning("invite_accept_refused reason=malformed user=%s", actor.user_id)
            raise NotFound("", REFUSED)
        try:
            return await self.invites.invite_accept(actor.user_id, token_hash(token))
        except (NotFound, Forbidden, Invalid) as e:
            log.warning("invite_accept_refused reason=%s user=%s", e.code, actor.user_id)
            raise NotFound("", REFUSED) from None

    async def revoke(self, actor: Actor, invite: UUID) -> bool:
        """False when the invite is not open in the actor's tenant."""
        return await self.invites.invite_revoke(actor.user_id, self._tenant(actor), invite)

    async def list(self, actor: Actor) -> list[Invite]:
        return await self.invites.invites_list(actor.user_id, self._tenant(actor))

    @staticmethod
    def _tenant(actor: Actor) -> UUID:
        if actor.tenant_id is None or not actor.can("team_manage"):
            raise Forbidden(code="permission_denied")
        return actor.tenant_id

    async def _limit(self, key: str, window: int, limit: int) -> None:
        hit = await self.guard.rate_limit_hit(key, window, limit)
        if not hit.allowed:
            raise TooManyAttempts(hit.retry_after)
