import json
from datetime import date, datetime, timedelta
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_rows
from rada.identity.actor import Membership
from rada.identity.deletion import DeletionDecision, DeletionOpened, DeletionRequest, QueuedDeletion
from rada.identity.roles import kinds_from
from rada.identity.store import (
    PENDING_PAGE,
    AutoApproval,
    AutoApprovedTechnician,
    BudgetHit,
    Contact,
    EmailOtpIssued,
    Invite,
    InviteNames,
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


def _permission_names(rows) -> list[str]:
    return [r[0] for r in rows if r[0]]


def _memberships(raw) -> tuple[Membership, ...]:
    items = json.loads(raw) if isinstance(raw, str | bytes) else (raw or [])
    out = []
    for m in items:
        scope = m.get("vehicle_scope")
        out.append(Membership(UUID(str(m["tenant_id"])), m["role"], frozenset(scope) if scope is not None else None))
    return tuple(out)


class PgIdentityStore:
    def __init__(self, db: Db):
        self.db = db

    async def otp_issue(self, phone: str, ip: str, code_hash: str, ttl_seconds: int) -> OtpIssued:
        row = await self.db.call_one("identity.otp_issue", phone, ip, code_hash, timedelta(seconds=ttl_seconds))
        return OtpIssued(row["outcome"], row["user_id"])

    async def email_otp_issue(self, email: str, ip: str, code_hash: str, ttl_seconds: int) -> EmailOtpIssued:
        row = await self.db.call_one("identity.email_otp_issue", email, ip, code_hash, timedelta(seconds=ttl_seconds))
        return EmailOtpIssued(row["outcome"], row["user_id"])

    async def otp_verify(self, phone: str, code_hash: str, ip: str, user_agent: str) -> OtpVerified:
        row = await self.db.call_one("identity.otp_verify", phone, code_hash, ip, user_agent)
        return OtpVerified(row["outcome"], row["user_id"], row["kind"])

    async def email_otp_verify(self, email: str, code_hash: str, ip: str, user_agent: str) -> OtpVerified:
        row = await self.db.call_one("identity.email_otp_verify", email, code_hash, ip, user_agent)
        return OtpVerified(row["outcome"], row["user_id"], row["kind"])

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
        row = await self.db.call_one(
            "identity.session_create",
            user_id,
            kind,
            token_hash,
            refresh_hash,
            access_expires_at,
            idle_seconds,
            absolute_expires_at,
            device_id,
            trusted,
            ip,
            user_agent,
        )
        return SessionCreated(row["session_id"], bool(row["new_device"]))

    async def session_get_actor(self, token_hash: str) -> SessionActor | None:
        row = await self.db.call_one("identity.session_get_actor", token_hash)
        if row is None or row["user_id"] is None:
            return None
        permissions = await self.db.call("identity.user_permissions", row["user_id"])
        return SessionActor(
            user_id=row["user_id"],
            kind=row["kind"],
            role=row["staff_role"],
            memberships=_memberships(row["memberships"]),
            session_id=row["session_id"],
            session_kind=row["session_kind"],
            stepped_up_until=row["stepped_up_until"],
            cooling_until=row["cooling_until"],
            device_id=row["device_id"],
            kinds=kinds_from(row.get("roles"), row["kind"]),
            permissions=frozenset(_permission_names(permissions)),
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
        row = await self.db.call_one(
            "identity.session_refresh",
            refresh_hash,
            new_token_hash,
            new_refresh_hash,
            access_expires_at,
            device_secret_hash,
            ip,
            user_agent,
        )
        return Refreshed(row["outcome"], row["session_id"], row["user_id"], row["kind"])

    async def session_revoke(self, actor: UUID, session_id: UUID) -> bool:
        return bool(await self.db.call_value("identity.session_revoke", actor, session_id))

    async def sessions_revoke_all(self, actor: UUID, user_id: UUID) -> int:
        return int(await self.db.call_value("identity.sessions_revoke_all", actor, user_id) or 0)

    async def sessions_list(self, actor: UUID) -> list[SessionInfo]:
        rows = await self.db.call("identity.sessions_list", actor)
        return [
            SessionInfo(
                r["session_id"],
                r["kind"],
                r["device_id"],
                r.get("device_name"),
                r["created_at"],
                r["last_seen"],
                r.get("trusted_until"),
                r.get("user_agent"),
            )
            for r in rows
        ]

    async def stepup_grant(self, session_id: UUID, until: datetime) -> None:
        await self.db.call_value("identity.stepup_grant", session_id, until)

    async def stepup_code_issue(self, session_id: UUID, code_hash: str, ttl_seconds: int) -> StepUpCodeIssued:
        row = await self.db.call_one(
            "identity.stepup_code_issue", session_id, code_hash, timedelta(seconds=ttl_seconds)
        )
        return StepUpCodeIssued(row["outcome"], row["phone"])

    async def stepup_email_issue(self, session_id: UUID, code_hash: str, ttl_seconds: int) -> StepUpEmailIssued:
        row = await self.db.call_one(
            "identity.stepup_email_issue", session_id, code_hash, timedelta(seconds=ttl_seconds)
        )
        return StepUpEmailIssued(row["outcome"], row["email"])

    async def stepup_code_verify(self, session_id: UUID, code_hash: str) -> StepUpVerifyOutcome:
        return await self.db.call_value("identity.stepup_code_verify", session_id, code_hash)

    async def staff_password_verify_begin(self, email: str, ip: str) -> StaffCredentials | None:
        row = await self.db.call_one("identity.staff_password_verify_begin", email, ip)
        if row is None or row["user_id"] is None:
            return None
        return StaffCredentials(row["user_id"], row["password_hash"], row["locked_until"])

    async def staff_password_verify_end(self, user_id: UUID, ok: bool, ip: str, user_agent: str) -> datetime | None:
        return await self.db.call_value("identity.staff_password_verify_end", user_id, ok, ip, user_agent)

    async def staff_login_pending_create(self, user_id: UUID, token_hash: str, expires_at: datetime) -> None:
        await self.db.call_value("identity.staff_login_pending_create", user_id, token_hash, expires_at)

    async def staff_login_otp_create(
        self, user_id: UUID, token_hash: str, code_hash: str, expires_at: datetime
    ) -> None:
        await self.db.call_value("identity.staff_login_otp_create", user_id, token_hash, code_hash, expires_at)

    async def staff_login_pending_get(self, token_hash: str) -> UUID | None:
        return await self.db.call_value("identity.staff_login_pending_get", token_hash)

    async def staff_login_pending_consume(self, token_hash: str) -> UUID | None:
        return await self.db.call_value("identity.staff_login_pending_consume", token_hash)

    async def staff_login_otp_verify(
        self, token_hash: str, code_hash: str, ip: str, user_agent: str
    ) -> StaffOtpVerified:
        row = await self.db.call_one("identity.staff_login_otp_verify", token_hash, code_hash, ip, user_agent)
        return StaffOtpVerified(row["outcome"], row["user_id"])

    async def staff_password_only(self, user_id: UUID) -> bool:
        return bool(await self.db.call_value("identity.staff_password_only", user_id))

    async def staff_totp_get(self, user_id: UUID) -> TotpRecord | None:
        row = await self.db.call_one("identity.staff_totp_get", user_id)
        if row is None or row["secret_enc"] is None:
            return None
        return TotpRecord(bytes(row["secret_enc"]), int(row["last_counter"] if row["last_counter"] is not None else -1))

    async def staff_totp_accept(self, user_id: UUID, counter: int) -> bool:
        return bool(await self.db.call_value("identity.staff_totp_accept", user_id, counter))

    async def staff_password_set(
        self, actor: UUID, user_id: UUID, password_hash: str, keep_session: UUID | None = None
    ) -> None:
        await self.db.call_value("identity.staff_password_set", actor, user_id, password_hash, keep_session)

    async def staff_password_link_issue(
        self, actor: UUID, user_id: UUID, token_hash: str, expires_at: datetime
    ) -> StaffLinkRecipient:
        row = await self.db.call_one("identity.staff_password_link_issue", actor, user_id, token_hash, expires_at)
        return StaffLinkRecipient(row["email"], row["name"])

    async def staff_password_link_peek(self, token_hash: str) -> StaffLinkHolder:
        row = await self.db.call_one("identity.staff_password_link_peek", token_hash)
        return StaffLinkHolder(row["user_id"], row["email"], row["name"], row["expires_at"])

    async def staff_password_link_redeem(self, token_hash: str, password_hash: str) -> UUID:
        return await self.db.call_value("identity.staff_password_link_redeem", token_hash, password_hash)

    async def staff_totp_set(self, actor: UUID, user_id: UUID, secret_enc: bytes) -> None:
        await self.db.call_value("identity.staff_totp_set", actor, user_id, secret_enc)

    async def staff_role_set(self, actor: UUID, user_id: UUID, role: str) -> None:
        await self.db.call_value("identity.staff_role_set", actor, user_id, role)

    async def pin_device_register(
        self,
        actor: UUID,
        session_id: UUID,
        device_id: UUID,
        secret_hash: str,
        name: str,
        platform: str,
    ) -> str:
        return await self.db.call_value(
            "identity.pin_device_register", actor, session_id, device_id, secret_hash, name, platform
        )

    async def pin_device_verify(self, user_id: UUID, device_id: UUID, secret_hash: str) -> bool:
        return bool(await self.db.call_value("identity.pin_device_verify", user_id, device_id, secret_hash))

    async def pin_device_refusal(self, user_id: UUID, device_id: UUID, secret_hash: str) -> str | None:
        return await self.db.call_value("identity.pin_device_refusal", user_id, device_id, secret_hash)

    async def pin_device_lockout(self, device_id: UUID, secret_hash: str) -> int:
        return int(await self.db.call_value("identity.pin_device_lockout", device_id, secret_hash) or 0)

    async def pin_device_approve(self, actor: UUID, user_id: UUID, device_id: UUID) -> bool:
        return bool(await self.db.call_value("identity.pin_device_approve", actor, user_id, device_id))

    async def pin_device_decline(self, actor: UUID, user_id: UUID, device_id: UUID) -> bool:
        return bool(await self.db.call_value("identity.pin_device_decline", actor, user_id, device_id))

    async def pin_devices_list(self, actor: UUID, user_id: UUID | None = None) -> list[MobileDevice]:
        return from_rows(MobileDevice, await self.db.call("identity.pin_devices_list", actor, user_id))

    async def pin_devices_pending(
        self, actor: UUID, user_id: UUID | None = None, limit: int = PENDING_PAGE
    ) -> PendingPhones:
        rows = await self.db.call("identity.pin_devices_pending", actor, user_id, limit)
        return PendingPhones(from_rows(PendingPhone, rows), rows[0]["total"] if rows else 0)

    async def phone_auto_approve_set(self, actor: UUID, user_id: UUID, until: datetime) -> AutoApproval:
        return from_row(AutoApproval, await self.db.call_one("identity.phone_auto_approve_set", actor, user_id, until))

    async def phone_auto_approve_clear(self, actor: UUID, user_id: UUID) -> bool:
        return bool(await self.db.call_value("identity.phone_auto_approve_clear", actor, user_id))

    async def phone_auto_approvals_list(self, actor: UUID) -> list[AutoApprovedTechnician]:
        return from_rows(AutoApprovedTechnician, await self.db.call("identity.phone_auto_approvals_list", actor))

    async def push_token_set(self, actor: UUID, session_id: UUID, token: str) -> None:
        await self.db.call_value("identity.push_token_set", actor, session_id, token)

    async def push_token_clear(self, actor: UUID, session_id: UUID) -> bool:
        return bool(await self.db.call_value("identity.push_token_clear", actor, session_id))

    async def deletion_request_open(self, actor: UUID, reason: str | None) -> DeletionOpened:
        row = (await self.db.call("identity.deletion_request_open", actor, reason))[0]
        request = DeletionRequest(row["id"], row["status"], row["reason"], row["requested_at"], row["due_by"])
        return DeletionOpened(request, bool(row["created"]))

    async def deletion_request_get(self, actor: UUID) -> DeletionRequest | None:
        rows = from_rows(DeletionRequest, await self.db.call("identity.deletion_request_get", actor))
        return rows[0] if rows else None

    async def deletion_requests_list(
        self, actor: UUID, after_requested_at: datetime | None, after_id: UUID | None, limit: int
    ) -> list[QueuedDeletion]:
        rows = await self.db.call("identity.deletion_requests_list", actor, after_requested_at, after_id, limit)
        return from_rows(QueuedDeletion, rows)

    async def deletion_request_complete(self, actor: UUID, request_id: UUID) -> DeletionDecision:
        rows = await self.db.call("identity.deletion_request_complete", actor, request_id)
        return from_rows(DeletionDecision, rows)[0]

    async def deletion_request_decline(self, actor: UUID, request_id: UUID, reason: str) -> DeletionDecision:
        rows = await self.db.call("identity.deletion_request_decline", actor, request_id, reason)
        return from_rows(DeletionDecision, rows)[0]

    async def pin_status(self, user_id: UUID) -> bool:
        return bool(await self.db.call_value("identity.pin_status", user_id))

    async def pin_set_first(self, actor: UUID, session_id: UUID, pin_hash: str) -> bool:
        return bool(await self.db.call_value("identity.pin_set_first", actor, session_id, pin_hash))

    async def pin_verify_begin(
        self, device_id: UUID, secret_hash: str, max_wrong: int, lock_seconds: int, ip: str, user_agent: str
    ) -> PinTry:
        row = await self.db.call_one(
            "identity.pin_verify_begin",
            device_id,
            secret_hash,
            max_wrong,
            timedelta(seconds=lock_seconds),
            ip,
            user_agent,
        )
        return from_row(PinTry, row)

    async def pin_verify_end(
        self, user_id: UUID, ok: bool, device_id: UUID, ip: str, user_agent: str
    ) -> datetime | None:
        return await self.db.call_value("identity.pin_verify_end", user_id, ok, device_id, ip, user_agent)

    async def pin_reset(
        self, user_id: UUID, device_id: UUID, secret_hash: str, pin_hash: str, ip: str, user_agent: str
    ) -> int:
        return int(
            await self.db.call_value("identity.pin_reset", user_id, device_id, secret_hash, pin_hash, ip, user_agent)
        )

    async def support_grant_create(self, actor: UUID, tenant_id: UUID, until: datetime) -> SupportGrant:
        row = await self.db.call_one("tenancy.support_grant_create", actor, tenant_id, until)
        return SupportGrant(row["grant_id"], row["until"])

    async def support_grant_end(self, actor: UUID, tenant_id: UUID) -> bool:
        return bool(await self.db.call_value("tenancy.support_grant_end", actor, tenant_id))

    async def support_grant_active(self, staff: UUID, tenant_id: UUID) -> SupportGrant | None:
        row = await self.db.call_one("tenancy.support_grant_active", staff, tenant_id)
        if row is None or row["grant_id"] is None:
            return None
        return SupportGrant(row["grant_id"], row["until"])

    async def support_view_record(self, grant_id: UUID, staff: UUID, what: str) -> None:
        await self.db.call_value("tenancy.support_view_record", grant_id, staff, what)

    async def user_contact(self, user_id: UUID) -> Contact | None:
        row = await self.db.call_one("identity.user_contact", user_id)
        if row is None or row["kind"] is None:
            return None
        return Contact(row["phone"], row["email"], row["kind"], row["status"], kinds_from(row["roles"], row["kind"]))

    async def user_profile(self, user_id: UUID) -> Profile:
        """The user as shown to itself: `identity.user_get` read as that user."""
        row = await self.db.call_one("identity.user_get", user_id, user_id)
        return Profile(
            row["id"],
            row["kind"],
            row["name"],
            row["phone"],
            row["email"],
            bool(row["has_password"]),
            bool(row["has_totp"]),
            row["cooling_until"],
            row["created_at"],
            kinds_from(row["roles"], row["kind"]),
        )

    async def phone_change_begin(
        self, actor: UUID, new_phone: str, code_hash: str, ttl_seconds: int
    ) -> PhoneChangeBeginOutcome:
        return await self.db.call_value(
            "identity.phone_change_begin", actor, new_phone, code_hash, timedelta(seconds=ttl_seconds)
        )

    async def phone_change_complete(self, actor: UUID, code_hash: str) -> PhoneChangeOutcome:
        return await self.db.call_value("identity.phone_change_complete", actor, code_hash)

    async def rate_limit_hit(self, key: str, window_seconds: int, limit: int) -> RateHit:
        row = await self.db.call_one("identity.rate_limit_hit", key, window_seconds, limit)
        return RateHit(bool(row["allowed"]), int(row["count"]), int(row["retry_after"]))

    async def rate_limit_clear(self, key: str) -> None:
        await self.db.call_value("identity.rate_limit_clear", key)

    async def budget_hit(self, principal: UUID, day: str, limit: int) -> BudgetHit:
        row = await self.db.call_one("identity.budget_hit", principal, date.fromisoformat(day), limit)
        return BudgetHit(int(row["count"]), bool(row["allowed"]))

    async def security_alert(self, rule: str, severity: str, subject: str, payload: dict) -> int:
        return int(await self.db.call_value("core.security_alert", rule, severity, subject, json.dumps(payload)))


class PgInviteStore:
    """Team invites (`rada_api`). The procedures check `team_manage`, the role list, the phone and the hash shape;
    accept runs as the invitee, who is not a member yet."""

    def __init__(self, db: Db):
        self.db = db

    async def invite_create(
        self, actor: UUID, tenant: UUID, phone: str, role: str, vehicle_scope: list[str] | None, token_hash: str
    ) -> Invite:
        """Revokes any open invite to the same phone in the tenant; lasts 72 hours."""
        row = await self.db.call_one("tenancy.invite_create", actor, tenant, phone, role, vehicle_scope, token_hash)
        return from_row(Invite, row)

    async def invite_accept(self, actor: UUID, token_hash: str) -> Membership:
        row = await self.db.call_one("tenancy.invite_accept", actor, token_hash)
        scope = row["vehicle_scope"]
        return Membership(row["tenant_id"], row["role"], frozenset(scope) if scope is not None else None)

    async def invite_revoke(self, actor: UUID, tenant: UUID, invite: UUID) -> bool:
        """False when the invite is not open in this tenant (a retry)."""
        return bool(await self.db.call_value("tenancy.invite_revoke", actor, tenant, invite))

    async def invites_list(self, actor: UUID, tenant: UUID) -> list[Invite]:
        """Open invites, newest first; expired ones are not listed."""
        return from_rows(Invite, await self.db.call("tenancy.invites_list", actor, tenant))

    async def invite_names(self, actor: UUID, tenant: UUID) -> InviteNames:
        """The inviter's own name and the fleet's, read as the inviter."""
        user = await self.db.call_one("identity.user_get", actor, actor)
        fleet = await self.db.call_one("tenancy.tenant_get", actor, tenant)
        return InviteNames(user["name"], fleet["name"])
