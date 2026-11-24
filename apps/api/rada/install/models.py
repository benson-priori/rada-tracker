from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID

CheckKind = Literal["power", "ignition", "gps", "sim", "tamper", "mounting"]
WindowKind = Literal["power", "ignition", "gps", "sim"]
PhotoKind = Literal["before", "after", "plate", "mounting"]
RequestStatus = Literal["new", "scheduled", "done", "cancelled"]
JobStatus = Literal["scheduled", "checks_running", "live", "returned", "cancelled"]


class Reach(Enum):
    EVERY_TENANT = "every_tenant"


EVERY_TENANT = Reach.EVERY_TENANT


@dataclass(frozen=True, slots=True)
class InstallRequest:
    id: UUID
    tenant_id: UUID
    vehicle_id: UUID | None
    plate: str
    contact_phone: str | None
    notes: str | None
    status: str
    job_id: UUID | None
    created_by: UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Technician:
    user_id: UUID
    name: str | None
    phone: str | None
    role: str | None
    employer: str
    fleets_allowed: list[UUID] | None
    has_device: bool
    active: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Job:
    id: UUID
    tenant_id: UUID
    request_id: UUID
    vehicle_id: UUID | None
    plate: str
    technician_id: UUID
    status: str
    imei: str | None
    scheduled_for: datetime
    started_at: datetime | None
    activated_at: datetime | None
    returned_at: datetime | None
    return_reason: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class JobCheck:
    id: UUID
    job_id: UUID
    kind: str
    result: str
    value: dict[str, Any] | None
    at: datetime
    by_user: UUID | None


@dataclass(frozen=True, slots=True)
class JobPhoto:
    id: UUID
    job_id: UUID
    kind: str
    storage_key: str
    sha256: str
    bytes: int
    content_type: str
    at: datetime


@dataclass(frozen=True, slots=True)
class IdentifyReply:
    """The job's identify as `install.job_identify_get` returns it; `response` is the unit's own text once it has
    answered."""

    status: str
    response: str | None
    created_at: datetime
    sent_at: datetime | None
    answered_at: datetime | None


@dataclass(frozen=True, slots=True)
class JobDeviceStatus:
    """The job's scanned unit as `install.job_device_status` returns it: the device row, its latest position (all
    None before the first report), the start of each check window, and `at`, the database's clock, which the
    windows were started on and are measured against."""

    imei: str
    online: bool
    last_seen: datetime | None
    sim_iccid: str | None
    attested_iccid: str | None
    attested_at: datetime | None
    quarantined: bool
    time: datetime | None
    received_at: datetime | None
    lat: float | None
    lon: float | None
    sats: int | None
    ignition: int | None
    voltage_mv: int | None
    speed: int | None
    power_started_at: datetime | None
    ignition_started_at: datetime | None
    gps_started_at: datetime | None
    sim_started_at: datetime | None
    at: datetime

    def started_at(self, kind: WindowKind) -> datetime | None:
        return {
            "power": self.power_started_at,
            "ignition": self.ignition_started_at,
            "gps": self.gps_started_at,
            "sim": self.sim_started_at,
        }[kind]


@dataclass(frozen=True, slots=True)
class Photo:
    kind: PhotoKind
    storage_key: str
    sha256: str
    bytes: int
    content_type: Literal["image/jpeg", "image/png"]


@dataclass(frozen=True, slots=True)
class RequestFilter:
    status: RequestStatus | None = None
    limit: int | None = None


@dataclass(frozen=True, slots=True)
class JobFilter:
    status: JobStatus | None = None
    technician_id: UUID | None = None
    since: datetime | None = None
    until: datetime | None = None
    q: str | None = None
    limit: int | None = None
    offset: int | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "technician_id": self.technician_id,
            "from": self.since,
            "to": self.until,
            "q": self.q,
            "limit": self.limit,
            "offset": self.offset,
        }
