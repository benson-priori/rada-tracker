from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from rada.core.errors import Conflict, Forbidden, Invalid, NotFound
from rada.identity import policy
from rada.identity.actor import Membership
from rada.identity.ports import Clock
from rada.identity.store import (
    APP_KINDS,
    AUTO_APPROVALS_SHOWN,
    PENDING_PAGE,
    AutoApproval,
    AutoApprovedTechnician,
    BudgetHit,
    Contact,
    EmailOtpIssued,
    MobileDevice,
    OtpIssued,
    OtpVerified,
    PendingPhone,
    PendingPhones,
    PhoneChangeBeginOutcome,
    PhoneChangeOutcome,
    PinTry,
    Profile,
    RateHit,
    Refreshed,
    SessionActor,
    SessionCreated,
    SessionInfo,
    SessionKind,
    StaffCredentials,
    StaffLinkHolder,
    StaffLinkRecipient,
    StaffOtpVerified,
    StepUpCodeIssued,
    StepUpEmailIssued,
    StepUpVerifyOutcome,
    SupportGrant,
    TotpRecord,
)

OTP_PHONE_PER_HOUR = 3
OTP_IP_PER_HOUR = 20
OTP_MAX_WRONG = 5
OTP_LOCK_SECONDS = 1800
STAFF_MAX_FAILURES = 10
STAFF_FAILURE_WINDOW = 900
STAFF_LOCK_SECONDS = 900
STEPUP_PER_HOUR = 3
STEPUP_MAX_WRONG = 5
PHONE_CHANGE_PER_HOUR = 3
NEW_DEVICE_DAYS = 90


@dataclass
class _User:
    user_id: UUID
    kind: str
    status: str = "active"
    phone: str | None = None
    email: str | None = None
    role: str | None = None
    memberships: list[Membership] = field(default_factory=list)
    password_hash: str | None = None
    totp_secret_enc: bytes | None = None
    totp_last_counter: int = -1
    cooling_until: datetime | None = None
    staff_failures: deque[datetime] = field(default_factory=deque)
    staff_locked_until: datetime | None = None
    password_only: bool = False
    name: str | None = None
    created_at: datetime | None = None
    roles: list[tuple[str, str | None]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if (self.kind, self.role) not in self.roles:
            self.roles.insert(0, (self.kind, self.role))

    @property
    def kinds(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(kind for kind, _ in self.roles))

    def set_role(self, role: str | None, kind: str | None = None) -> None:
        """Re-grants the role of `kind` (the primary kind when omitted), keeping the legacy scalar in step."""
        kind = kind or self.kind
        self.roles = [(k, role if k == kind else r) for k, r in self.roles]
        if kind == self.kind:
            self.role = role

    def role_in(self, kind: str) -> str | None:
        return next((role for k, role in self.roles if k == kind), None)

    def permissions(self) -> frozenset[str]:
        """The union across every role; an owner's rights live in its memberships, not here."""
        granted: set[str] = set()
        for kind, role in self.roles:
            if kind != "owner_user" and role is not None:
                granted |= policy.permissions_for(kind, role)
        return frozenset(granted)


@dataclass
class _Session:
    session_id: UUID
    user_id: UUID
    kind: str
    token_hash: str
    refresh_hash: str
    previous_refresh_hash: str | None
    access_expires_at: datetime
    idle_seconds: int
    absolute_expires_at: datetime
    device_id: UUID | None
    trusted: bool
    ip: str
    user_agent: str
    created_at: datetime
    last_seen: datetime
    revoked_at: datetime | None = None


@dataclass
class _Device:
    device_id: UUID
    user_id: UUID
    secret_hash: str
    name: str
    platform: str
    status: str = "active"
    created_at: datetime | None = None
    approved_at: datetime | None = None

    def published(self) -> MobileDevice:
        assert self.created_at is not None
        return MobileDevice(
            self.device_id, self.user_id, self.name, self.platform, self.status, self.created_at, self.approved_at
        )


@dataclass
class _Code:
    code_hash: str
    expires_at: datetime


@dataclass
class _Attempts:
    wrong: int = 0
    locked_until: datetime | None = None


@dataclass
class _Link:
    user_id: UUID
    issued_by: UUID
    expires_at: datetime
    used_at: datetime | None = None
    voided_at: datetime | None = None

    def open_at(self, now: datetime) -> bool:
        return self.used_at is None and self.voided_at is None and self.expires_at > now


@dataclass
class _Pin:
    pin_hash: str
    wrong: int = 0
    locked_until: datetime | None = None
    set_at: datetime | None = None


class MemoryIdentityStore:
    def __init__(self, clock: Clock):
        self.clock = clock
        self.users: dict[UUID, _User] = {}
        self.sessions: dict[UUID, _Session] = {}
        self.devices: dict[UUID, _Device] = {}
        self.auto_approvals: dict[UUID, AutoApproval] = {}
        self.push_tokens: dict[UUID, str] = {}
        self.pins: dict[UUID, _Pin] = {}
        self.grants: dict[UUID, datetime] = {}
        self.pending_logins: dict[str, tuple[UUID, datetime]] = {}
        self.pending_login_otps: dict[str, tuple[UUID, str, int, datetime]] = {}
        self.password_links: dict[str, _Link] = {}
        self.otp_codes: dict[str, _Code] = {}
        self.otp_attempts: dict[str, _Attempts] = {}
        self.email_otp_codes: dict[str, _Code] = {}
        self.email_otp_attempts: dict[str, _Attempts] = {}
        self.stepup_codes: dict[UUID, _Code] = {}
        self.stepup_attempts: dict[UUID, _Attempts] = {}
        self.phone_changes: dict[UUID, tuple[str, _Code]] = {}
        self.phone_change_attempts: dict[UUID, _Attempts] = {}
        self.support_grants: dict[UUID, SupportGrant] = {}
        self.windows: dict[str, deque[datetime]] = {}
        self.budgets: dict[tuple[UUID, str], int] = {}
        self.audit: list[tuple[UUID | None, str, dict]] = []
        self.login_events: list[dict] = []
        self.alerts: list[dict] = []
        self._alert_seq = 0

    def now(self) -> datetime:
        return self.clock.now()

    def seed_user(
        self,
        kind: str,
        *,
        phone: str | None = None,
        email: str | None = None,
        role: str | None = None,
        memberships: list[tuple[UUID, str, frozenset[str] | None]] | None = None,
        status: str = "active",
        password_hash: str | None = None,
        totp_secret_enc: bytes | None = None,
        user_id: UUID | None = None,
        name: str | None = None,
        also: list[tuple[str, str | None]] | None = None,
    ) -> UUID:
        """`also` lists further (kind, role) pairs the user holds beyond `kind` and `role`."""
        uid = user_id or uuid4()
        self.users[uid] = _User(
            user_id=uid,
            kind=kind,
            status=status,
            phone=phone,
            email=email,
            role=role,
            name=name,
            memberships=[Membership(t, r, s) for t, r, s in (memberships or [])],
            password_hash=password_hash,
            totp_secret_enc=totp_secret_enc,
            roles=[(kind, role), *(also or [])],
        )
        return uid

    def user_by_phone(self, phone: str) -> _User | None:
        return next((u for u in self.users.values() if u.phone == phone and u.status == "active"), None)

    def user_by_email(self, email: str) -> _User | None:
        return next(
            (
                u
                for u in self.users.values()
                if u.email == email.lower() and "staff" in u.kinds and u.status == "active"
            ),
            None,
        )

    def otp_user_by_email(self, email: str) -> _User | None:
        clean = email.strip().lower()
        return next(
            (u for u in self.users.values() if u.email == clean and u.status == "active"),
            None,
        )

    def _hit(self, key: str, window_seconds: int, limit: int) -> RateHit:
        now = self.now()
        q = self.windows.setdefault(key, deque())
        cutoff = now - timedelta(seconds=window_seconds)
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= limit:
            retry = int((q[0] - cutoff).total_seconds()) + 1
            return RateHit(False, len(q), max(retry, 1))
        q.append(now)
        return RateHit(True, len(q), 0)

    def _user(self, user_id: UUID) -> _User:
        u = self.users.get(user_id)
        if u is None:
            raise NotFound(code="user_unknown")
        return u

    def _record(self, actor: UUID | None, what: str, meta: dict | None = None) -> None:
        self.audit.append((actor, what, meta or {}))

    def _event(self, kind: str, outcome: str, **meta) -> None:
        self.login_events.append({"kind": kind, "outcome": outcome, "at": self.now(), **meta})

    async def otp_issue(self, phone: str, ip: str, code_hash: str, ttl_seconds: int) -> OtpIssued:
        now = self.now()
        attempts = self.otp_attempts.get(phone)
        if attempts and attempts.locked_until and now < attempts.locked_until:
            self._event("otp_issue", "locked", phone_last3=phone[-3:], ip=ip)
            return OtpIssued("locked")
        if not self._hit(f"otp_send:phone:{phone}", 3600, OTP_PHONE_PER_HOUR).allowed:
            self._event("otp_issue", "phone_limited", phone_last3=phone[-3:], ip=ip)
            return OtpIssued("phone_limited")
        if not self._hit(f"otp_send:ip:{ip}", 3600, OTP_IP_PER_HOUR).allowed:
            self._event("otp_issue", "ip_limited", phone_last3=phone[-3:], ip=ip)
            return OtpIssued("ip_limited")
        user = self.user_by_phone(phone)
        if user is None:
            self._event("otp_issue", "unknown_phone", phone_last3=phone[-3:], ip=ip)
            return OtpIssued("unknown_phone")
        self.otp_codes[phone] = _Code(code_hash, now + timedelta(seconds=ttl_seconds))
        self._event("otp_issue", "sent", user_id=user.user_id, phone_last3=phone[-3:], ip=ip)
        return OtpIssued("sent", user.user_id)

    async def otp_verify(self, phone: str, code_hash: str, ip: str, user_agent: str) -> OtpVerified:
        now = self.now()
        attempts = self.otp_attempts.setdefault(phone, _Attempts())
        if attempts.locked_until and now < attempts.locked_until:
            self._event("otp_verify", "locked", phone_last3=phone[-3:], ip=ip)
            return OtpVerified("locked")
        if attempts.locked_until and now >= attempts.locked_until:
            attempts.wrong, attempts.locked_until = 0, None

        def fail(outcome: str) -> OtpVerified:
            attempts.wrong += 1
            if attempts.wrong >= OTP_MAX_WRONG:
                attempts.locked_until = now + timedelta(seconds=OTP_LOCK_SECONDS)
                self._event("otp_verify", "locked", phone_last3=phone[-3:], ip=ip)
                return OtpVerified("locked")
            self._event("otp_verify", outcome, phone_last3=phone[-3:], ip=ip)
            return OtpVerified(outcome)

        code = self.otp_codes.get(phone)
        user = self.user_by_phone(phone)
        if code is None or user is None:
            return fail("unknown")
        if now > code.expires_at:
            return fail("expired")
        if code.code_hash != code_hash:
            return fail("wrong")
        del self.otp_codes[phone]
        attempts.wrong = 0
        self._event("otp_verify", "ok", user_id=user.user_id, phone_last3=phone[-3:], ip=ip, user_agent=user_agent)
        return OtpVerified("ok", user.user_id, user.kind)

    async def email_otp_issue(self, email: str, ip: str, code_hash: str, ttl_seconds: int) -> EmailOtpIssued:
        clean = email.strip().lower()
        now = self.now()
        attempts = self.email_otp_attempts.get(clean)
        if attempts and attempts.locked_until and now < attempts.locked_until:
            self._event("otp_issue", "locked", ip=ip)
            return EmailOtpIssued("locked")
        if not self._hit(f"otp_send:email:{clean}", 3600, OTP_PHONE_PER_HOUR).allowed:
            self._event("otp_issue", "email_limited", ip=ip)
            return EmailOtpIssued("email_limited")
        if not self._hit(f"otp_send:ip:{ip}", 3600, OTP_IP_PER_HOUR).allowed:
            self._event("otp_issue", "ip_limited", ip=ip)
            return EmailOtpIssued("ip_limited")
        user = self.otp_user_by_email(clean)
        if user is None:
            self._event("otp_issue", "unknown_email", ip=ip)
            return EmailOtpIssued("unknown_email")
        self.email_otp_codes[clean] = _Code(code_hash, now + timedelta(seconds=ttl_seconds))
        self._event("otp_issue", "sent", user_id=user.user_id, ip=ip)
        return EmailOtpIssued("sent", user.user_id)

    async def email_otp_verify(self, email: str, code_hash: str, ip: str, user_agent: str) -> OtpVerified:
        clean = email.strip().lower()
        now = self.now()
        attempts = self.email_otp_attempts.setdefault(clean, _Attempts())
        if attempts.locked_until and now < attempts.locked_until:
            self._event("otp_verify", "locked", ip=ip)
            return OtpVerified("locked")
        if attempts.locked_until and now >= attempts.locked_until:
            attempts.wrong, attempts.locked_until = 0, None

        def fail(outcome: str) -> OtpVerified:
            attempts.wrong += 1
            if attempts.wrong >= OTP_MAX_WRONG:
                attempts.locked_until = now + timedelta(seconds=OTP_LOCK_SECONDS)
                self._event("otp_verify", "locked", ip=ip)
                return OtpVerified("locked")
            self._event("otp_verify", outcome, ip=ip)
            return OtpVerified(outcome)

        code = self.email_otp_codes.get(clean)
        user = self.otp_user_by_email(clean)
        if code is None or user is None:
            return fail("unknown")
        if now > code.expires_at:
            return fail("expired")
        if code.code_hash != code_hash:
            return fail("wrong")
        del self.email_otp_codes[clean]
        attempts.wrong = 0
        self._event("otp_verify", "ok", user_id=user.user_id, ip=ip, user_agent=user_agent)
        return OtpVerified("ok", user.user_id, user.kind)

    async def session_create(
        self,
        user_id: UUID,
        kind: SessionKind,
        token_hash: str,
        refresh_hash: str,
        access_expires_at: datetime,
        idle_seconds: int,
        absolute_expires_at: datetime,
        device_id: UUID | None,
        trusted: bool,
        ip: str,
        user_agent: str,
    ) -> SessionCreated:
        now = self.now()
        if user_id not in self.users:
            raise NotFound(code="user_unknown")
        held = self.users[user_id].kinds
        if "staff" not in held if kind == "staff" else APP_KINDS.isdisjoint(held):
            raise Invalid(code="kind_invalid")
        if kind == "mobile":
            device = self.devices.get(device_id) if device_id else None
            if device is None or device.user_id != user_id or device.status != "active":
                raise NotFound(code="device_unknown")
        since = now - timedelta(days=NEW_DEVICE_DAYS)
        seen = [s for s in self.sessions.values() if s.user_id == user_id and s.created_at >= since]
        if kind == "mobile":
            new_device = not any(s.device_id == device_id for s in seen)
        else:
            new_device = not any(s.user_agent == user_agent for s in seen)
        sid = uuid4()
        self.sessions[sid] = _Session(
            sid,
            user_id,
            kind,
            token_hash,
            refresh_hash,
            None,
            access_expires_at,
            idle_seconds,
            absolute_expires_at,
            device_id,
            trusted,
            ip,
            user_agent,
            now,
            now,
        )
        self._event("session_create", "ok", user_id=user_id, ip=ip, user_agent=user_agent, new_device=new_device)
        return SessionCreated(sid, new_device)

    def _live(self, s: _Session) -> bool:
        now = self.now()
        user = self.users.get(s.user_id)
        return (
            s.revoked_at is None
            and user is not None
            and user.status == "active"
            and now <= s.access_expires_at
            and now <= s.last_seen + timedelta(seconds=s.idle_seconds)
            and now <= s.absolute_expires_at
        )

    async def session_get_actor(self, token_hash: str) -> SessionActor | None:
        s = next((x for x in self.sessions.values() if x.token_hash == token_hash), None)
        if s is None or not self._live(s):
            return None
        s.last_seen = self.now()
        user = self.users[s.user_id]
        grant = self.grants.get(s.session_id)
        stepped = grant if grant and grant > self.now() else None
        return SessionActor(
            user_id=user.user_id,
            kind=user.kind,
            role=user.role,
            memberships=tuple(user.memberships),
            session_id=s.session_id,
            session_kind=s.kind,
            stepped_up_until=stepped,
            cooling_until=user.cooling_until,
            device_id=s.device_id,
            kinds=user.kinds,
            permissions=user.permissions(),
        )

    async def session_refresh(
        self,
        refresh_hash: str,
        new_token_hash: str,
        new_refresh_hash: str,
        access_expires_at: datetime,
        device_secret_hash: str | None,
        ip: str,
        user_agent: str,
    ) -> Refreshed:
        now = self.now()
        reused = next((x for x in self.sessions.values() if x.previous_refresh_hash == refresh_hash), None)
        if reused is not None:
            reused.revoked_at = now
            self.grants.pop(reused.session_id, None)
            self._record(reused.user_id, "identity.refresh_reuse", {"session_id": str(reused.session_id)})
            self._event("refresh", "reused", user_id=reused.user_id, ip=ip)
            return Refreshed("reused", reused.session_id, reused.user_id, reused.kind)
        s = next((x for x in self.sessions.values() if x.refresh_hash == refresh_hash), None)
        user = self.users.get(s.user_id) if s else None
        if (
            s is None
            or s.revoked_at is not None
            or now > s.absolute_expires_at
            or now > s.last_seen + timedelta(seconds=s.idle_seconds)
            or user is None
            or user.status != "active"
        ):
            self._event("refresh", "invalid", ip=ip)
            return Refreshed("invalid")
        if s.kind == "mobile":
            device = self.devices.get(s.device_id) if s.device_id else None
            if device is None or device.status != "active" or device_secret_hash != device.secret_hash:
                self._event("refresh", "device_mismatch", user_id=s.user_id, ip=ip)
                return Refreshed("device_mismatch", s.session_id, s.user_id, s.kind)
        s.previous_refresh_hash, s.refresh_hash, s.token_hash = s.refresh_hash, new_refresh_hash, new_token_hash
        s.access_expires_at, s.last_seen = access_expires_at, now
        self._event("refresh", "rotated", user_id=s.user_id, ip=ip)
        return Refreshed("rotated", s.session_id, s.user_id, s.kind)

    def _is_staff_manager(self, actor: UUID) -> bool:
        u = self.users.get(actor)
        return u is not None and "staff_manage" in u.permissions()

    async def session_revoke(self, actor: UUID, session_id: UUID) -> bool:
        s = self.sessions.get(session_id)
        if s is None or s.revoked_at is not None:
            return False
        if s.user_id != actor and not self._is_staff_manager(actor):
            return False
        s.revoked_at = self.now()
        self.grants.pop(session_id, None)
        self._record(actor, "identity.session_revoked", {"session_id": str(session_id)})
        return True

    async def sessions_revoke_all(self, actor: UUID, user_id: UUID) -> int:
        if actor != user_id and not self._is_staff_manager(actor):
            raise Forbidden(code="permission_denied")
        n = 0
        for s in self.sessions.values():
            if s.user_id == user_id and s.revoked_at is None:
                s.revoked_at = self.now()
                self.grants.pop(s.session_id, None)
                n += 1
        self.pending_logins = {k: v for k, v in self.pending_logins.items() if v[0] != user_id}
        self.pending_login_otps = {k: v for k, v in self.pending_login_otps.items() if v[0] != user_id}
        self._record(actor, "identity.sessions_revoked_all", {"user_id": str(user_id), "count": n})
        return n

    async def sessions_list(self, actor: UUID) -> list[SessionInfo]:
        out = []
        for s in sorted(self.sessions.values(), key=lambda x: x.created_at, reverse=True):
            if s.user_id == actor and self._live(s):
                device = self.devices.get(s.device_id) if s.device_id else None
                out.append(
                    SessionInfo(
                        s.session_id,
                        s.kind,
                        s.device_id,
                        device.name if device else None,
                        s.created_at,
                        s.last_seen,
                        s.absolute_expires_at if s.trusted else None,
                        s.user_agent,
                    )
                )
        return out

    async def stepup_grant(self, session_id: UUID, until: datetime) -> None:
        if session_id not in self.sessions:
            raise NotFound(code="session_unknown")
        self.grants[session_id] = until

    async def stepup_code_issue(self, session_id: UUID, code_hash: str, ttl_seconds: int) -> StepUpCodeIssued:
        s = self.sessions.get(session_id)
        if s is None:
            raise NotFound(code="session_unknown")
        if not self._hit(f"stepup_send:{session_id}", 3600, STEPUP_PER_HOUR).allowed:
            return StepUpCodeIssued("limited")
        self.stepup_codes[session_id] = _Code(code_hash, self.now() + timedelta(seconds=ttl_seconds))
        return StepUpCodeIssued("sent", self.users[s.user_id].phone)

    async def stepup_email_issue(self, session_id: UUID, code_hash: str, ttl_seconds: int) -> StepUpEmailIssued:
        s = self.sessions.get(session_id)
        if s is None or s.revoked_at is not None or self.now() > s.absolute_expires_at:
            raise NotFound(code="session_unknown")
        u = self.users[s.user_id]
        if u.status != "active":
            raise NotFound(code="session_unknown")
        if not u.email:
            raise Invalid(code="email_missing")
        if not self._hit(f"stepup_send:{session_id}", 3600, STEPUP_PER_HOUR).allowed:
            return StepUpEmailIssued("limited")
        self.stepup_codes[session_id] = _Code(code_hash, self.now() + timedelta(seconds=ttl_seconds))
        return StepUpEmailIssued("sent", u.email)

    async def stepup_code_verify(self, session_id: UUID, code_hash: str) -> StepUpVerifyOutcome:
        now = self.now()
        attempts = self.stepup_attempts.setdefault(session_id, _Attempts())
        if attempts.locked_until and now < attempts.locked_until:
            return "locked"
        code = self.stepup_codes.get(session_id)
        outcome: StepUpVerifyOutcome
        if code is None or now > code.expires_at:
            outcome = "expired"
        elif code.code_hash != code_hash:
            outcome = "wrong"
        else:
            del self.stepup_codes[session_id]
            attempts.wrong = 0
            return "ok"
        attempts.wrong += 1
        if attempts.wrong >= STEPUP_MAX_WRONG:
            attempts.locked_until = now + timedelta(seconds=OTP_LOCK_SECONDS)
            return "locked"
        return outcome

    async def staff_password_verify_begin(self, email: str, ip: str) -> StaffCredentials | None:
        u = self.user_by_email(email)
        if u is None or u.password_hash is None:
            return None
        return StaffCredentials(u.user_id, u.password_hash, u.staff_locked_until)

    async def staff_password_verify_end(self, user_id: UUID, ok: bool, ip: str, user_agent: str) -> datetime | None:
        now = self.now()
        u = self.users[user_id]
        if ok:
            u.staff_failures.clear()
            self._event("staff_password", "ok", user_id=user_id, ip=ip, user_agent=user_agent)
            return u.staff_locked_until if u.staff_locked_until and now < u.staff_locked_until else None
        u.staff_failures.append(now)
        cutoff = now - timedelta(seconds=STAFF_FAILURE_WINDOW)
        while u.staff_failures and u.staff_failures[0] < cutoff:
            u.staff_failures.popleft()
        if len(u.staff_failures) >= STAFF_MAX_FAILURES:
            u.staff_locked_until = now + timedelta(seconds=STAFF_LOCK_SECONDS)
        self._event("staff_password", "wrong", user_id=user_id, ip=ip, user_agent=user_agent)
        return u.staff_locked_until if u.staff_locked_until and now < u.staff_locked_until else None

    async def staff_login_pending_create(self, user_id: UUID, token_hash: str, expires_at: datetime) -> None:
        self.pending_logins[token_hash] = (user_id, expires_at)

    async def staff_login_pending_get(self, token_hash: str) -> UUID | None:
        item = self.pending_logins.get(token_hash)
        if item is None or self.now() > item[1]:
            return None
        return item[0]

    async def staff_login_pending_consume(self, token_hash: str) -> UUID | None:
        item = self.pending_logins.pop(token_hash, None)
        if item is None or self.now() > item[1]:
            return None
        return item[0]

    async def staff_login_otp_create(
        self, user_id: UUID, token_hash: str, code_hash: str, expires_at: datetime
    ) -> None:
        now = self.now()
        self.pending_login_otps = {
            k: v for k, v in self.pending_login_otps.items() if not (v[0] == user_id and v[3] <= now)
        }
        self.pending_login_otps[token_hash] = (user_id, code_hash, 0, expires_at)

    async def staff_login_otp_verify(
        self, token_hash: str, code_hash: str, ip: str, user_agent: str
    ) -> StaffOtpVerified:
        row = self.pending_login_otps.get(token_hash)
        if row is None:
            return StaffOtpVerified("invalid")
        user_id, expected_hash, wrong, expires_at = row
        if self.now() >= expires_at:
            self.pending_login_otps.pop(token_hash, None)
            return StaffOtpVerified("invalid")
        if expected_hash == code_hash:
            self.pending_login_otps.pop(token_hash, None)
            self._event("staff_totp", "ok", user_id=user_id, ip=ip, user_agent=user_agent)
            return StaffOtpVerified("ok", user_id)
        wrong += 1
        if wrong >= 5:
            self.pending_login_otps.pop(token_hash, None)
            self._event("staff_totp", "locked", user_id=user_id, ip=ip, user_agent=user_agent)
            return StaffOtpVerified("locked")
        self.pending_login_otps[token_hash] = (user_id, expected_hash, wrong, expires_at)
        self._event("staff_totp", "wrong", user_id=user_id, ip=ip, user_agent=user_agent)
        return StaffOtpVerified("wrong")

    async def staff_password_only(self, user_id: UUID) -> bool:
        u = self.users.get(user_id)
        return bool(u and "staff" in u.kinds and u.status == "active" and u.password_hash and u.password_only)

    async def staff_totp_get(self, user_id: UUID) -> TotpRecord | None:
        u = self.users.get(user_id)
        if u is None or u.totp_secret_enc is None:
            return None
        return TotpRecord(u.totp_secret_enc, u.totp_last_counter)

    async def staff_totp_accept(self, user_id: UUID, counter: int) -> bool:
        u = self.users[user_id]
        if counter <= u.totp_last_counter:
            self._event("staff_totp", "replay", user_id=user_id)
            return False
        u.totp_last_counter = counter
        self._event("staff_totp", "ok", user_id=user_id)
        return True

    async def staff_password_set(
        self, actor: UUID, user_id: UUID, password_hash: str, keep_session: UUID | None = None
    ) -> None:
        if actor != user_id and not self._is_staff_manager(actor):
            raise Forbidden(code="permission_denied")
        self.users[user_id].password_hash = password_hash
        for s in self.sessions.values():
            if s.user_id == user_id and s.revoked_at is None and s.session_id != keep_session:
                s.revoked_at = self.now()
                self.grants.pop(s.session_id, None)
        self._record(actor, "identity.staff_password_set", {"user_id": str(user_id)})

    def _awaits_first_password(self, user_id: UUID) -> _User | None:
        u = self.users.get(user_id)
        if u is None or u.status != "active" or u.email is None or u.password_hash is not None:
            return None
        return u if u.role_in("staff") is not None else None

    async def staff_password_link_issue(
        self, actor: UUID, user_id: UUID, token_hash: str, expires_at: datetime
    ) -> StaffLinkRecipient:
        if not self._is_staff_manager(actor):
            raise Forbidden(code="permission_denied")
        if expires_at <= self.now() or expires_at > self.now() + timedelta(hours=72):
            raise Invalid(code="lifetime_invalid")
        u = self.users.get(user_id)
        if u is None or u.status != "active" or u.email is None or u.role_in("staff") is None:
            raise NotFound(code="user_unknown")
        if u.password_hash is not None:
            raise Conflict(code="password_set")
        for link in self.password_links.values():
            if link.user_id == user_id and link.used_at is None and link.voided_at is None:
                link.voided_at = self.now()
        self.password_links[token_hash] = _Link(user_id, actor, expires_at)
        self._record(actor, "identity.staff_password_link_issued", {"user_id": str(user_id)})
        return StaffLinkRecipient(u.email, u.name)

    async def staff_password_link_peek(self, token_hash: str) -> StaffLinkHolder:
        link = self.password_links.get(token_hash)
        u = self._awaits_first_password(link.user_id) if link is not None and link.open_at(self.now()) else None
        if link is None or u is None or u.email is None:
            raise NotFound(code="link_invalid")
        return StaffLinkHolder(u.user_id, u.email, u.name, link.expires_at)

    async def staff_password_link_redeem(self, token_hash: str, password_hash: str) -> UUID:
        holder = await self.staff_password_link_peek(token_hash)
        self.users[holder.user_id].password_hash = password_hash
        self.password_links[token_hash].used_at = self.now()
        for s in self.sessions.values():
            if s.user_id == holder.user_id and s.revoked_at is None:
                s.revoked_at = self.now()
                self.grants.pop(s.session_id, None)
        self._record(holder.user_id, "identity.staff_password_link_redeemed", {"user_id": str(holder.user_id)})
        return holder.user_id

    async def staff_totp_set(self, actor: UUID, user_id: UUID, secret_enc: bytes) -> None:
        if actor != user_id and not self._is_staff_manager(actor):
            raise Forbidden(code="permission_denied")
        u = self.users[user_id]
        u.totp_secret_enc, u.totp_last_counter = secret_enc, -1
        self._record(actor, "identity.staff_totp_set", {"user_id": str(user_id)})

    async def staff_role_set(self, actor: UUID, user_id: UUID, role: str) -> None:
        if not self._is_staff_manager(actor):
            raise Forbidden(code="permission_denied")
        if role not in policy.STAFF_ROLES:
            raise Conflict(code="role_unknown")
        supers = sum(1 for u in self.users.values() if u.role_in("staff") == "super" and u.user_id != user_id)
        if role == "super" and not policy.can_add_super_admin(supers):
            raise Conflict(code="super_admin_cap")
        target = self.users[user_id]
        target.set_role(role, "staff")
        self._record(actor, "identity.staff_role_set", {"user_id": str(user_id), "role": role})

    async def pin_device_register(
        self,
        actor: UUID,
        session_id: UUID,
        device_id: UUID,
        secret_hash: str,
        name: str,
        platform: str,
    ) -> str:
        u = self.users[actor]
        if "owner_user" not in u.kinds and "technician" not in u.kinds:
            raise Forbidden(code="not_mobile_user")
        status = "active"
        if "technician" in u.kinds and any(d.user_id == actor and d.status == "active" for d in self.devices.values()):
            status = "pending"
        now = self.now()
        self.devices[device_id] = _Device(
            device_id, actor, secret_hash, name, platform, status, now, now if status == "active" else None
        )
        if status == "active":
            u.cooling_until = self.now() + timedelta(hours=24)
        self._record(actor, "identity.device_registered", {"device_id": str(device_id), "status": status})
        return status

    async def pin_device_verify(self, user_id: UUID, device_id: UUID, secret_hash: str) -> bool:
        d = self.devices.get(device_id)
        return d is not None and d.user_id == user_id and d.status == "active" and d.secret_hash == secret_hash

    async def pin_device_refusal(self, user_id: UUID, device_id: UUID, secret_hash: str) -> str | None:
        d = self.devices.get(device_id)
        if d is None or d.user_id != user_id or d.secret_hash != secret_hash or d.status not in ("pending", "locked"):
            return None
        return d.status

    async def pin_device_lockout(self, device_id: UUID, secret_hash: str) -> int:
        d = self.devices.get(device_id)
        if d is None or d.secret_hash != secret_hash:
            return 0
        d.status = "locked"
        n = 0
        for s in self.sessions.values():
            if s.device_id == device_id and s.revoked_at is None:
                s.revoked_at = self.now()
                self.grants.pop(s.session_id, None)
                n += 1
        self._record(None, "identity.device_lockout", {"device_id": str(device_id), "count": n})
        return n

    async def pin_device_approve(self, actor: UUID, user_id: UUID, device_id: UUID) -> bool:
        if not self._staff_with(actor, "technicians_edit"):
            raise Forbidden(code="permission_denied")
        approved = self.devices.get(device_id)
        if approved is None or approved.user_id != user_id:
            raise NotFound(code="device_unknown")
        if approved.status == "active":
            return False
        if self.users[user_id].status != "active":
            raise Conflict(code="user_disabled")
        if approved.status != "pending":
            raise Conflict(code="device_not_pending")
        locked = []
        for d in self.devices.values():
            if d.user_id == user_id and d.device_id != device_id and d.status in ("active", "pending"):
                d.status = "locked"
                locked.append(str(d.device_id))
                for s in self.sessions.values():
                    if s.device_id == d.device_id and s.revoked_at is None:
                        s.revoked_at = self.now()
                        self.grants.pop(s.session_id, None)
        approved.status, approved.approved_at = "active", self.now()
        self._record(
            actor,
            "identity.device_approved",
            {"user_id": str(user_id), "device_id": str(device_id), "locked": sorted(locked)},
        )
        return True

    async def pin_device_decline(self, actor: UUID, user_id: UUID, device_id: UUID) -> bool:
        if not self._staff_with(actor, "technicians_edit"):
            raise Forbidden(code="permission_denied")
        declined = self.devices.get(device_id)
        if declined is None or declined.user_id != user_id:
            raise NotFound(code="device_unknown")
        if declined.status == "locked":
            return False
        if declined.status != "pending":
            raise Conflict(code="device_not_pending")
        declined.status = "locked"
        self._record(actor, "identity.device_declined", {"user_id": str(user_id), "device_id": str(device_id)})
        return True

    def _staff_with(self, actor: UUID, permission: str) -> bool:
        a = self.users.get(actor)
        return a is not None and permission in a.permissions()

    async def pin_devices_list(self, actor: UUID, user_id: UUID | None = None) -> list[MobileDevice]:
        user = user_id or actor
        if user != actor and not self._staff_with(actor, "technicians_view"):
            raise Forbidden(code="permission_denied")
        found = [d.published() for d in self.devices.values() if d.user_id == user]
        return sorted(found, key=lambda d: d.created_at, reverse=True)

    async def pin_devices_pending(
        self, actor: UUID, user_id: UUID | None = None, limit: int = PENDING_PAGE
    ) -> PendingPhones:
        if not self._staff_with(actor, "technicians_view"):
            raise Forbidden(code="permission_denied")
        if not 1 <= limit <= PENDING_PAGE:
            raise Invalid(code="limit_invalid")
        waiting = sorted(
            (
                (d, self.users[d.user_id])
                for d in self.devices.values()
                if d.status == "pending"
                and "technician" in self.users[d.user_id].kinds
                and user_id in (None, d.user_id)
            ),
            key=lambda pair: (pair[0].created_at, str(pair[0].device_id)),
        )
        items = [
            PendingPhone(d.device_id, d.user_id, d.name, d.platform, d.created_at, u.name or "", u.phone, u.status)
            for d, u in waiting[:limit]
        ]
        return PendingPhones(items, len(waiting))

    async def phone_auto_approve_set(self, actor: UUID, user_id: UUID, until: datetime) -> AutoApproval:
        if not self._staff_with(actor, "technicians_edit"):
            raise Forbidden(code="permission_denied")
        now = self.now()
        if until <= now:
            raise Invalid(code="until_invalid")
        u = self.users.get(user_id)
        if u is None or "technician" not in u.kinds:
            raise NotFound(code="technician_unknown")
        if u.status != "active":
            raise Conflict(code="user_disabled")
        self.auto_approvals[user_id] = AutoApproval(user_id, until, now)
        self._record(actor, "identity.phone_auto_approve_set", {"user_id": str(user_id), "until": until.isoformat()})
        return self.auto_approvals[user_id]

    async def phone_auto_approve_clear(self, actor: UUID, user_id: UUID) -> bool:
        if not self._staff_with(actor, "technicians_edit"):
            raise Forbidden(code="permission_denied")
        if self.auto_approvals.pop(user_id, None) is None:
            return False
        self._record(actor, "identity.phone_auto_approve_cleared", {"user_id": str(user_id)})
        return True

    async def phone_auto_approvals_list(self, actor: UUID) -> list[AutoApprovedTechnician]:
        if not self._staff_with(actor, "technicians_view"):
            raise Forbidden(code="permission_denied")
        now = self.now()
        live = sorted((a for a in self.auto_approvals.values() if a.until > now), key=lambda a: (a.until, a.user_id))
        shown = [(a, self.users[a.user_id]) for a in live[:AUTO_APPROVALS_SHOWN]]
        return [AutoApprovedTechnician(a.user_id, u.name, u.phone, a.until, a.set_at) for a, u in shown]

    def _mobile_device(self, actor: UUID, session_id: UUID, *, active: bool) -> UUID:
        s = self.sessions.get(session_id)
        d = self.devices.get(s.device_id) if s is not None and s.device_id else None
        ok = s is not None and s.user_id == actor and s.kind == "mobile" and self._live(s) and d is not None
        if not ok or (active and d.status != "active"):
            raise Forbidden(code="not_mobile_session")
        return d.device_id

    async def push_token_set(self, actor: UUID, session_id: UUID, token: str) -> None:
        if not re.fullmatch(r"Expo(nent)?PushToken\[[A-Za-z0-9_-]{1,64}\]", token or ""):
            raise Invalid(code="token_invalid")
        device_id = self._mobile_device(actor, session_id, active=True)
        if self.push_tokens.get(device_id) == token:
            return
        moved = next((d for d, t in self.push_tokens.items() if t == token and d != device_id), None)
        if moved is not None:
            del self.push_tokens[moved]
        self.push_tokens[device_id] = token
        meta = {"device_id": str(device_id)} | ({"moved_from": str(moved)} if moved else {})
        self._record(actor, "identity.push_token_set", meta)

    async def push_token_clear(self, actor: UUID, session_id: UUID) -> bool:
        device_id = self._mobile_device(actor, session_id, active=False)
        if self.push_tokens.pop(device_id, None) is None:
            return False
        self._record(actor, "identity.push_token_cleared", {"device_id": str(device_id)})
        return True

    def _assert_member(self, actor: UUID, tenant_id: UUID, perm: str) -> Membership:
        u = self.users.get(actor)
        if u is None or u.status != "active":
            raise Forbidden(code="actor_unknown")
        m = next((m for m in u.memberships if m.tenant_id == tenant_id), None)
        if m is None:
            raise Forbidden(code="not_a_member")
        if perm not in policy.permissions_for("owner_user", m.role):
            raise Forbidden(code="permission_denied")
        return m

    async def support_grant_create(self, actor: UUID, tenant_id: UUID, until: datetime) -> SupportGrant:
        self._assert_member(actor, tenant_id, "support_grant")
        existing = self.support_grants.get(tenant_id)
        grant = SupportGrant(existing.grant_id if existing and existing.until > self.now() else uuid4(), until)
        self.support_grants[tenant_id] = grant
        self._record(actor, "tenancy.support_grant_created", {"tenant_id": str(tenant_id), "until": until.isoformat()})
        return grant

    async def support_grant_end(self, actor: UUID, tenant_id: UUID) -> bool:
        self._assert_member(actor, tenant_id, "support_grant")
        g = self.support_grants.pop(tenant_id, None)
        self._record(actor, "tenancy.support_grant_ended", {"tenant_id": str(tenant_id)})
        return g is not None and g.until > self.now()

    async def support_grant_active(self, staff: UUID, tenant_id: UUID) -> SupportGrant | None:
        u = self.users.get(staff)
        if u is None or "fleet_view_granted" not in u.permissions():
            raise Forbidden(code="permission_denied")
        g = self.support_grants.get(tenant_id)
        return g if g and g.until > self.now() else None

    async def support_view_record(self, grant_id: UUID, staff: UUID, what: str) -> None:
        self._record(staff, "tenancy.support_view", {"grant_id": str(grant_id), "what": what})

    async def user_contact(self, user_id: UUID) -> Contact | None:
        u = self.users.get(user_id)
        return Contact(u.phone, u.email, u.kind, u.status, u.kinds) if u else None

    async def user_profile(self, user_id: UUID) -> Profile:
        u = self._user(user_id)
        return Profile(
            u.user_id,
            u.kind,
            u.name,
            u.phone,
            u.email,
            u.password_hash is not None,
            u.totp_secret_enc is not None,
            u.cooling_until,
            u.created_at or self.now(),
            u.kinds,
        )

    async def phone_change_begin(
        self, actor: UUID, new_phone: str, code_hash: str, ttl_seconds: int
    ) -> PhoneChangeBeginOutcome:
        u = self._user(actor)
        if "owner_user" not in u.kinds and "technician" not in u.kinds:
            raise Forbidden(code="not_mobile_user")
        if u.cooling_until and self.now() < u.cooling_until:
            raise Forbidden(code="cooling_period")
        if not self._hit(f"phone_change:{actor}", 3600, PHONE_CHANGE_PER_HOUR).allowed:
            return "limited"
        if any(other.phone == new_phone for other in self.users.values()):
            return "phone_in_use"
        self.phone_changes[actor] = (new_phone, _Code(code_hash, self.now() + timedelta(seconds=ttl_seconds)))
        return "sent"

    async def phone_change_complete(self, actor: UUID, code_hash: str) -> PhoneChangeOutcome:
        u = self._user(actor)
        now = self.now()
        pending = self.phone_changes.get(actor)
        if pending is None:
            return "expired"
        attempts = self.phone_change_attempts.setdefault(actor, _Attempts())
        if attempts.locked_until and now < attempts.locked_until:
            return "locked"
        new_phone, code = pending
        outcome: PhoneChangeOutcome
        if now > code.expires_at:
            outcome = "expired"
        elif code.code_hash != code_hash:
            outcome = "wrong"
        else:
            del self.phone_changes[actor]
            if any(other.phone == new_phone for other in self.users.values()):
                return "phone_in_use"
            old, u.phone, u.cooling_until = u.phone, new_phone, now + timedelta(hours=24)
            attempts.wrong, attempts.locked_until = 0, None
            self._record(actor, "identity.phone_changed", {"old_last3": (old or "")[-3:], "new_last3": new_phone[-3:]})
            return "ok"
        attempts.wrong += 1
        if attempts.wrong >= OTP_MAX_WRONG:
            attempts.locked_until = now + timedelta(seconds=OTP_LOCK_SECONDS)
            return "locked"
        return outcome

    async def rate_limit_hit(self, key: str, window_seconds: int, limit: int) -> RateHit:
        return self._hit(key, window_seconds, limit)

    async def rate_limit_clear(self, key: str) -> None:
        self.windows.pop(key, None)

    async def pin_status(self, user_id: UUID) -> bool:
        return user_id in self.pins

    async def pin_set_first(self, actor: UUID, session_id: UUID, pin_hash: str) -> bool:
        if not pin_hash.startswith("$argon2id$"):
            raise Invalid(code="hash_invalid")
        device_id = self._mobile_device(actor, session_id, active=True)
        if actor in self.pins:
            return False
        self.pins[actor] = _Pin(pin_hash, set_at=self.now())
        self._record(actor, "identity.pin_set", {"device_id": str(device_id)})
        return True

    async def pin_verify_begin(
        self, device_id: UUID, secret_hash: str, max_wrong: int, lock_seconds: int, ip: str, user_agent: str
    ) -> PinTry:
        d = self.devices.get(device_id)
        user = self.users.get(d.user_id) if d is not None else None
        if d is None or d.secret_hash != secret_hash or user is None or user.status != "active":
            self._event("pin_verify", "invalid_device", ip=ip)
            return PinTry("invalid_device")
        if d.status != "active":
            self._event("pin_verify", f"phone_{d.status}", user_id=d.user_id, ip=ip)
            return PinTry("phone_pending" if d.status == "pending" else "phone_locked", d.user_id)
        pin = self.pins.get(d.user_id)
        if pin is None:
            self._event("pin_verify", "no_pin", user_id=d.user_id, ip=ip)
            return PinTry("no_pin", d.user_id)
        now = self.now()
        if pin.locked_until is not None and pin.locked_until > now:
            self._event("pin_verify", "locked", user_id=d.user_id, ip=ip)
            return PinTry("locked", d.user_id, None, pin.locked_until)
        if pin.locked_until is not None:
            pin.wrong, pin.locked_until = 0, None
        pin.wrong += 1
        if pin.wrong >= max_wrong:
            pin.locked_until = now + timedelta(seconds=lock_seconds)
        return PinTry("check", d.user_id, pin.pin_hash, pin.locked_until)

    async def pin_verify_end(
        self, user_id: UUID, ok: bool, device_id: UUID, ip: str, user_agent: str
    ) -> datetime | None:
        pin = self.pins.get(user_id)
        if pin is None:
            raise NotFound(code="user_unknown")
        if ok:
            pin.wrong, pin.locked_until = 0, None
            self._event("pin_verify", "ok", user_id=user_id, ip=ip)
            return None
        if pin.locked_until is not None and pin.locked_until > self.now():
            self._event("pin_verify", "locked", user_id=user_id, ip=ip)
            await self.security_alert("pin_locked", "medium", str(user_id), {"device_id": str(device_id), "ip": ip})
            return pin.locked_until
        self._event("pin_verify", "wrong", user_id=user_id, ip=ip)
        return None

    async def pin_reset(
        self, user_id: UUID, device_id: UUID, secret_hash: str, pin_hash: str, ip: str, user_agent: str
    ) -> int:
        if not pin_hash.startswith("$argon2id$"):
            raise Invalid(code="hash_invalid")
        d = self.devices.get(device_id)
        if d is None or d.user_id != user_id or d.secret_hash != secret_hash or d.status != "active":
            raise NotFound(code="device_unknown")
        self.pins[user_id] = _Pin(pin_hash, set_at=self.now())
        now = self.now()
        live = [s for s in self.sessions.values() if s.user_id == user_id and s.revoked_at is None]
        others = sum(1 for s in live if s.device_id != device_id and now <= s.absolute_expires_at)
        for s in live:
            s.revoked_at = now
            self.grants.pop(s.session_id, None)
        self.pending_logins = {k: v for k, v in self.pending_logins.items() if v[0] != user_id}
        mine = {x.device_id for x in self.devices.values() if x.user_id == user_id and x.device_id != device_id}
        removed = [x for x in self.push_tokens if x in mine]
        for x in removed:
            del self.push_tokens[x]
        self._event("pin_reset", "ok", user_id=user_id, ip=ip, others=others)
        self._record(
            user_id,
            "identity.pin_reset",
            {"device_id": str(device_id), "sessions_ended": others, "push_tokens_removed": len(removed)},
        )
        return others

    async def budget_hit(self, principal: UUID, day: str, limit: int) -> BudgetHit:
        k = (principal, day)
        count = self.budgets.get(k, 0)
        if count >= limit:
            return BudgetHit(count, False)
        self.budgets[k] = count + 1
        return BudgetHit(count + 1, True)

    async def security_alert(self, rule: str, severity: str, subject: str, payload: dict) -> int:
        self._alert_seq += 1
        self.alerts.append(
            {"id": self._alert_seq, "rule": rule, "severity": severity, "subject": subject, "payload": payload}
        )
        return self._alert_seq
