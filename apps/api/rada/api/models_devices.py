"""Request and response shapes of the staff tracker routes. Requests forbid unknown fields, so a caller cannot set a
tracker's status or quarantine through them, and its fleet only through the assign route's one field; a command's
text and answer come back with the trackers' access secrets masked by the database."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from rada.api.security.models import Plate, ResponseModel, StrictModel
from rada.devices.admin import ICCID_PATTERN, Command, Device, Rejected

DeviceStatus = Literal["stock", "assigned", "online", "offline", "tamper", "retired"]
CommandStatus = Literal["queued", "sent", "answered", "timeout", "expired", "cancelled"]
IMEI_PATTERN = r"^[0-9]{15}$"
Imei = Annotated[str, Field(pattern=IMEI_PATTERN)]
Iccid = Annotated[str, Field(pattern=ICCID_PATTERN)]


class StockIn(StrictModel):
    imei: Imei
    model: Annotated[str, Field(min_length=1, max_length=32)]
    sim_iccid: Iccid | None = None
    plate: Plate | None = None


class TrackerAssignIn(StrictModel):
    tenant_id: UUID = Field(description="The fleet whose inventory the tracker joins; its owner can then link it.")


class QuarantineClearIn(StrictModel):
    accept_iccid: bool = Field(
        description="True makes the SIM the tracker last reported the inventory SIM; false keeps the inventory SIM."
    )
    expected_iccid: Iccid | None = Field(
        default=None,
        description="The reported SIM the clerk saw, required with accept_iccid true. A tracker that has reported "
        "another SIM since is refused with 409 attestation_changed.",
    )

    @model_validator(mode="after")
    def names_the_sim_it_accepts(self) -> Self:
        if self.accept_iccid and self.expected_iccid is None:
            raise ValueError("expected_iccid_required")
        return self


class TrackerOut(ResponseModel):
    imei: str
    model: str
    sim_iccid: str | None
    firmware: str | None
    profile: str | None
    status: DeviceStatus
    tenant_id: UUID | None
    plate: str | None
    first_seen: datetime | None
    last_seen: datetime | None
    peer: str | None
    online: bool
    quarantined: bool
    attested_iccid: str | None
    attested_at: datetime | None
    sim_matches: bool | None
    commissioned_at: datetime | None
    created_at: datetime

    @classmethod
    def of(cls, d: Device) -> "TrackerOut":
        return cls(
            imei=d.imei,
            model=d.model,
            sim_iccid=d.sim_iccid,
            firmware=d.firmware,
            profile=d.profile,
            status=d.status,
            tenant_id=d.tenant_id,
            plate=d.plate,
            first_seen=d.first_seen,
            last_seen=d.last_seen,
            peer=d.peer,
            online=d.online,
            quarantined=d.quarantined,
            attested_iccid=d.attested_iccid,
            attested_at=d.attested_at,
            sim_matches=d.sim_matches,
            commissioned_at=d.commissioned_at,
            created_at=d.created_at,
        )


class TrackersOut(ResponseModel):
    """`total` counts every tracker the filter reaches, not just this page."""

    items: list[TrackerOut]
    total: int


class RejectedOut(ResponseModel):
    imei: str
    attempts: int
    first_seen: datetime
    last_seen: datetime
    peer: str | None

    @classmethod
    def of(cls, r: Rejected) -> "RejectedOut":
        return cls(imei=r.imei, attempts=r.attempts, first_seen=r.first_seen, last_seen=r.last_seen, peer=r.peer)


class RejectedListOut(ResponseModel):
    items: list[RejectedOut]


class CommandOut(ResponseModel):
    id: int
    imei: str
    command: str
    status: CommandStatus
    source: str
    created_at: datetime
    sent_at: datetime | None
    answered_at: datetime | None
    response: str | None

    @classmethod
    def of(cls, c: Command) -> "CommandOut":
        return cls(
            id=c.id,
            imei=c.imei,
            command=c.command,
            status=c.status,
            source=c.source,
            created_at=c.created_at,
            sent_at=c.sent_at,
            answered_at=c.answered_at,
            response=c.response,
        )


class CommandsOut(ResponseModel):
    items: list[CommandOut]
