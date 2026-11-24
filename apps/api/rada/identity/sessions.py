from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from rada.identity.errors import Unauthenticated
from rada.identity.ports import Clock
from rada.identity.store import IdentityStore, SessionActor, SessionInfo, SessionKind
from rada.identity.tokens import new_token, token_hash, token_kind

ACCESS_SECONDS = 15 * 60
PENDING_LOGIN_SECONDS = 120

# Idle logout is off for now: idle equals the absolute lifetime. To turn it back on, untrusted web was 30 minutes
# and staff 15 minutes.
LIFETIMES: dict[tuple[str, bool], tuple[int, int]] = {
    ("web", False): (12 * 3600, 12 * 3600),
    ("web", True): (30 * 86400, 30 * 86400),
    ("mobile", False): (30 * 86400, 90 * 86400),
    ("mobile", True): (30 * 86400, 90 * 86400),
    ("staff", False): (12 * 3600, 12 * 3600),
    ("staff", True): (12 * 3600, 12 * 3600),
}


@dataclass(frozen=True, slots=True)
class TokenPair:
    access_token: str
    refresh_token: str
    access_expires_at: datetime
    session_id: UUID
    kind: str
    new_device: bool = False


class Sessions:
    def __init__(self, store: IdentityStore, clock: Clock):
        self.store = store
        self.clock = clock

    async def create(
        self,
        user_id: UUID,
        kind: SessionKind,
        *,
        device_id: UUID | None,
        trusted: bool,
        ip: str,
        user_agent: str,
    ) -> TokenPair:
        now = self.clock.now()
        idle, absolute = LIFETIMES[(kind, trusted)]
        access, refresh = new_token("at"), new_token("rt")
        expires = now + timedelta(seconds=ACCESS_SECONDS)
        created = await self.store.session_create(
            user_id,
            kind,
            token_hash(access),
            token_hash(refresh),
            expires,
            idle,
            now + timedelta(seconds=absolute),
            device_id,
            trusted,
            ip,
            user_agent,
        )
        return TokenPair(access, refresh, expires, created.session_id, kind, created.new_device)

    async def refresh(self, refresh_token: str, *, ip: str, user_agent: str, device_secret: str | None) -> TokenPair:
        if token_kind(refresh_token) != "rt":
            raise Unauthenticated(code="invalid_refresh")
        access, new_refresh = new_token("at"), new_token("rt")
        expires = self.clock.now() + timedelta(seconds=ACCESS_SECONDS)
        r = await self.store.session_refresh(
            token_hash(refresh_token),
            token_hash(access),
            token_hash(new_refresh),
            expires,
            token_hash(device_secret) if device_secret and token_kind(device_secret) == "ds" else None,
            ip,
            user_agent,
        )
        if r.outcome == "reused":
            await self.store.security_alert(
                "refresh_reuse",
                "high",
                str(r.user_id),
                {"session_id": str(r.session_id), "ip": ip},
            )
        if r.outcome != "rotated" or r.session_id is None or r.kind is None:
            raise Unauthenticated(code="invalid_refresh")
        return TokenPair(access, new_refresh, expires, r.session_id, r.kind)

    async def actor_from_token(self, access_token: str) -> SessionActor | None:
        if token_kind(access_token) != "at":
            return None
        return await self.store.session_get_actor(token_hash(access_token))

    async def revoke(self, actor_user_id: UUID, session_id: UUID) -> bool:
        return await self.store.session_revoke(actor_user_id, session_id)

    async def revoke_all(self, actor_user_id: UUID, user_id: UUID) -> int:
        return await self.store.sessions_revoke_all(actor_user_id, user_id)

    async def list(self, actor_user_id: UUID) -> list[SessionInfo]:
        return await self.store.sessions_list(actor_user_id)
