"""Request and response shapes of the staff onboarding, team and report routes. Requests forbid unknown fields, so a
caller cannot set what the route does not name; responses carry no hash, secret or token."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from rada.api.security.models import Email, Name, PhoneE164, Plate, ResponseModel, StrictModel
from rada.identity.delivery import Outcome
from rada.identity.store import Invite
from rada.identity.users import User, UserKind, UserStatus
from rada.reports.models import FleetDay, KmSource, VehicleDay, VehicleDaysPage
from rada.tenancy.models import Member, MemberRole, Tenant, TenantKind, TenantStatus, Transfer, TransferStatus

Scope = Annotated[list[Plate], Field(min_length=1, max_length=500)]
"""A vehicle scope names at least one plate; null means every vehicle."""


class UserCreateIn(StrictModel):
    kind: UserKind
    phone: PhoneE164 | None = None
    email: Email | None = None
    name: Name
    role: Annotated[str, Field(min_length=1, max_length=40)] | None = None


class UserStatusIn(StrictModel):
    status: UserStatus


class UserRoleGrantIn(StrictModel):
    """One more kind for an existing user: null `role` for owner_user, `in_house` or `contractor` for a technician,
    `super`, `ops`, `finance` or `support` for staff. The procedure checks the pairing."""

    kind: UserKind
    role: Annotated[str, Field(min_length=1, max_length=40)] | None = None


class StaffRoleIn(StrictModel):
    role: Literal["super", "ops", "finance", "support"]


class StaffAlertPhoneIn(StrictModel):
    phone: PhoneE164


class UserOut(ResponseModel):
    id: UUID
    kind: UserKind
    phone: str | None
    email: str | None
    name: str | None
    role: str | None
    status: UserStatus
    cooling_until: datetime | None
    has_password: bool
    has_totp: bool
    created_at: datetime
    kinds: list[UserKind]

    @classmethod
    def of(cls, u: User) -> "UserOut":
        return cls(
            id=u.id,
            kind=u.kind,
            kinds=list(u.kinds),
            phone=u.phone,
            email=u.email,
            name=u.name,
            role=u.role,
            status=u.status,
            cooling_until=u.cooling_until,
            has_password=u.has_password,
            has_totp=u.has_totp,
            created_at=u.created_at,
        )


class UsersOut(ResponseModel):
    """One page, newest first. `total` counts every user the filter reaches, across all pages."""

    items: list[UserOut]
    total: int


class FleetCreateIn(StrictModel):
    kind: TenantKind
    name: Annotated[str, Field(min_length=1, max_length=120)]
    owner_user_id: UUID


class FleetStatusIn(StrictModel):
    status: TenantStatus


class FleetUpdateIn(StrictModel):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    owner_name: Annotated[str, Field(min_length=1, max_length=120)]
    owner_email: Email | None


class FleetOut(ResponseModel):
    """`owner_name` is how the office identifies a customer; `name` is the fleet's own name, which for a sacco is
    its number. Both are null-safe: a fleet with no active owner membership has no owner to name. The owner's phone
    is deliberately not published here, because naming the customer does not need it."""

    id: UUID
    kind: TenantKind
    name: str
    status: TenantStatus
    owner_user_id: UUID | None
    owner_name: str | None
    created_at: datetime

    @classmethod
    def of(cls, t: Tenant) -> "FleetOut":
        return cls(
            id=t.id,
            kind=t.kind,
            name=t.name,
            status=t.status,
            owner_user_id=t.owner_user_id,
            owner_name=t.owner_name,
            created_at=t.created_at,
        )


class FleetsOut(ResponseModel):
    """One page, newest first. `total` counts every fleet the filter reaches, across all pages."""

    items: list[FleetOut]
    total: int


class MemberSetIn(StrictModel):
    """Both fields are required, so leaving one out never resets it: send the scope as it should be after the call."""

    role: MemberRole
    vehicle_scope: Scope | None


class MemberOut(ResponseModel):
    user_id: UUID
    role: str
    vehicle_scope: list[str] | None
    name: str | None
    phone: str | None
    since: datetime

    @classmethod
    def of(cls, m: Member, *, phone: bool) -> "MemberOut":
        """`phone` only for those who manage the team: a viewer sees who is in it, not their numbers."""
        return cls(
            user_id=m.user_id,
            role=m.role,
            vehicle_scope=m.vehicle_scope,
            name=m.name,
            phone=m.phone if phone else None,
            since=m.since,
        )


class MembersOut(ResponseModel):
    items: list[MemberOut]


class InviteIn(StrictModel):
    phone: PhoneE164
    role: MemberRole
    vehicle_scope: Scope | None = None


class InviteOut(ResponseModel):
    id: UUID
    phone: str
    role: str
    vehicle_scope: list[str] | None
    invited_by: UUID
    expires_at: datetime
    created_at: datetime

    @classmethod
    def of(cls, i: Invite) -> "InviteOut":
        return cls(
            id=i.id,
            phone=i.phone,
            role=i.role,
            vehicle_scope=i.vehicle_scope,
            invited_by=i.invited_by,
            expires_at=i.expires_at,
            created_at=i.created_at,
        )


class InvitesOut(ResponseModel):
    items: list[InviteOut]


class InviteSentOut(ResponseModel):
    """`sms` is how the invite SMS went. `pending` means it is still on its way: look again before inviting the
    number again. Anything else but `sent` means the owner should invite the number again."""

    invite: InviteOut
    sms: Outcome | Literal["pending"]


class InviteAcceptIn(StrictModel):
    """Any text up to 64 characters: a malformed token gets the same 404 as an unknown one."""

    token: Annotated[str, Field(min_length=1, max_length=64)]


class TransferStartIn(StrictModel):
    phone: PhoneE164


class TransferOut(ResponseModel):
    """A phone is null unless the audience may see it: staff see both, the owner sees the target's number (which
    they typed), the target sees neither."""

    id: UUID
    tenant_id: UUID
    fleet_name: str
    status: TransferStatus
    expired: bool
    from_user: UUID
    from_name: str | None
    from_phone: str | None
    to_user: UUID
    to_name: str | None
    to_phone: str | None
    started_at: datetime
    accepted_at: datetime | None
    confirmed_at: datetime | None
    completed_at: datetime | None
    expires_at: datetime

    @classmethod
    def of(cls, t: Transfer, *, viewer: Literal["owner", "target", "staff"]) -> "TransferOut":
        return cls(
            id=t.id,
            tenant_id=t.tenant_id,
            fleet_name=t.fleet_name,
            status=t.status,
            expired=t.expired,
            from_user=t.from_user,
            from_name=t.from_name,
            from_phone=t.from_phone if viewer == "staff" else None,
            to_user=t.to_user,
            to_name=t.to_name,
            to_phone=t.to_phone if viewer in ("owner", "staff") else None,
            started_at=t.started_at,
            accepted_at=t.accepted_at,
            confirmed_at=t.confirmed_at,
            completed_at=t.completed_at,
            expires_at=t.expires_at,
        )


class TransfersOut(ResponseModel):
    items: list[TransferOut]


class TransferStartedOut(ResponseModel):
    """`sms` is how the target's SMS went; the owner's own notice is not reported here. `pending` means the
    target's SMS is still on its way: look again before starting another transfer to the number."""

    transfer: TransferOut
    sms: Outcome | Literal["pending"]


class FleetDayOut(ResponseModel):
    """The money fields are null, never 0, when the member may not see money."""

    day: date
    vehicles: int
    trips: int
    km_m: int
    km_source: KmSource | None
    expected_cents: int | None
    taken_cents: int | None
    cash_cents: int | None
    cents_per_km: int | None
    trip_km_m: int

    @classmethod
    def of(cls, d: FleetDay) -> "FleetDayOut":
        return cls(
            day=d.day,
            vehicles=d.vehicles,
            trips=d.trips,
            km_m=d.km_m,
            km_source=d.km_source,
            expected_cents=d.expected_cents,
            taken_cents=d.taken_cents,
            cash_cents=d.cash_cents,
            cents_per_km=d.cents_per_km,
            trip_km_m=d.trip_km_m,
        )


class FleetDaysOut(ResponseModel):
    items: list[FleetDayOut]


class VehicleDayOut(ResponseModel):
    vehicle_id: UUID
    plate: str
    day: date
    trips: int
    km_m: int
    km_source: KmSource | None
    expected_cents: int | None
    taken_cents: int | None
    cash_cents: int | None
    cents_per_km: int | None

    @classmethod
    def of(cls, d: VehicleDay) -> "VehicleDayOut":
        return cls(
            vehicle_id=d.vehicle_id,
            plate=d.plate,
            day=d.day,
            trips=d.trips,
            km_m=d.km_m,
            km_source=d.km_source,
            expected_cents=d.expected_cents,
            taken_cents=d.taken_cents,
            cash_cents=d.cash_cents,
            cents_per_km=d.cents_per_km,
        )


class VehicleDaysOut(ResponseModel):
    """One row per vehicle per day, by plate then day. Pass `after_plate` back for the next page; null on the last."""

    items: list[VehicleDayOut]
    after_plate: str | None

    @classmethod
    def of(cls, page: VehicleDaysPage) -> "VehicleDaysOut":
        return cls(items=[VehicleDayOut.of(r) for r in page.rows], after_plate=page.after_plate)
