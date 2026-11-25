"""Request and response shapes of the office's phone approval, decline and auto-approval routes. A phone is shown by
its id, the name the app gave it and its platform, never by its secret or the secret's hash."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field

from rada.api.security.models import ResponseModel, StrictModel
from rada.api.sms_wait import SmsStatus
from rada.identity.store import (
    AUTO_APPROVALS_SHOWN,
    PENDING_PAGE,
    AutoApproval,
    AutoApprovedTechnician,
    MobileDevice,
    PendingPhone,
)
from rada.identity.users import UserStatus

PENDING_SHOWN = PENDING_PAGE
"""The most waiting phones one answer lists, oldest first; `total` still counts them all."""

Platform = Literal["android", "ios"]
PhoneStatus = Literal["active", "pending", "locked"]


class PhoneDecisionIn(StrictModel):
    user_id: UUID
    """The technician whose phone the office is approving or declining; a phone of anyone else answers
    `phone_unknown`."""


class PhoneOut(ResponseModel):
    device_id: UUID
    user_id: UUID
    name: str
    platform: Platform
    status: PhoneStatus
    created_at: datetime
    approved_at: datetime | None

    @classmethod
    def of(cls, d: MobileDevice) -> "PhoneOut":
        return cls(
            device_id=d.device_id,
            user_id=d.user_id,
            name=d.name,
            platform=d.platform,
            status=d.status,
            created_at=d.created_at,
            approved_at=d.approved_at,
        )


class PhoneApprovedOut(ResponseModel):
    phone: PhoneOut
    changed: bool
    """False when the phone was already the technician's active one: nothing was signed out or recorded again."""
    sms: SmsStatus | Literal["not_sent"]
    """How the technician's SMS went. `sent` means the provider took it. `pending` means it is still on its way.
    `not_sent` means the approval changed nothing, so no SMS went this time. Anything else means it did not reach
    them: `undeliverable` also covers a technician with no number or who is disabled. Call them."""


class PhoneDeclinedOut(ResponseModel):
    phone: PhoneOut
    changed: bool
    """False when the phone was already locked: nothing was recorded again."""


class PendingCountOut(ResponseModel):
    total: int
    """How many technicians' phones are waiting for approval, so the office can show it without listing them."""


class PendingPhoneOut(ResponseModel):
    """A phone waiting for approval, with who registered it so the office can call them before approving."""

    device_id: UUID
    user_id: UUID
    name: str
    platform: Platform
    created_at: datetime
    technician_name: str
    technician_phone: str | None
    technician_status: UserStatus

    @classmethod
    def of(cls, p: PendingPhone) -> "PendingPhoneOut":
        return cls(
            device_id=p.device_id,
            user_id=p.user_id,
            name=p.name,
            platform=p.platform,
            created_at=p.created_at,
            technician_name=p.technician_name,
            technician_phone=p.technician_phone,
            technician_status=p.technician_status,
        )


class PendingPhonesOut(ResponseModel):
    items: Annotated[list[PendingPhoneOut], Field(max_length=PENDING_SHOWN)]
    total: int


class PhoneAutoApproveIn(StrictModel):
    until: AwareDatetime
    """When the switch ends, with its offset; it must be in the future (`until_invalid`). The office sends the end of
    the chosen day in East Africa Time."""


class PhoneAutoApproval(ResponseModel):
    user_id: UUID
    until: datetime
    set_at: datetime

    @classmethod
    def of(cls, a: AutoApproval) -> "PhoneAutoApproval":
        return cls(user_id=a.user_id, until=a.until, set_at=a.set_at)


class PhoneAutoApprovalItem(ResponseModel):
    """A technician whose new phones are approved automatically now."""

    user_id: UUID
    name: str | None
    """Null once the technician's account was erased; the switch stays listed until it ends or is turned off."""
    phone: str | None
    until: datetime
    set_at: datetime

    @classmethod
    def of(cls, t: AutoApprovedTechnician) -> "PhoneAutoApprovalItem":
        return cls(user_id=t.user_id, name=t.name, phone=t.phone, until=t.until, set_at=t.set_at)


class PhoneAutoApprovals(ResponseModel):
    items: Annotated[list[PhoneAutoApprovalItem], Field(max_length=AUTO_APPROVALS_SHOWN)]
    """Only switches still in date, soonest to end first."""
