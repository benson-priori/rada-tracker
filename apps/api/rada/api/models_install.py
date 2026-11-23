"""Request and response shapes of a technician's job routes. Requests forbid unknown fields, so a technician cannot
set a job's status, a window kind's result, or the time a phone position was taken; responses leave out the tenant,
request, vehicle and user identifiers the job's office side keeps, and a photo's storage key."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import Field

from rada.api.models_devices import Imei
from rada.api.security.models import ResponseModel, StrictModel
from rada.install.field import CheckRun, PhonePosition
from rada.install.models import CheckKind, WindowKind


class RowOut(ResponseModel):
    @classmethod
    def of(cls, row: object) -> Self:
        return cls.model_validate({name: getattr(row, name) for name in cls.model_fields})


class JobOut(RowOut):
    id: UUID
    plate: str
    status: str
    imei: str | None
    scheduled_for: datetime
    started_at: datetime | None
    activated_at: datetime | None
    returned_at: datetime | None
    return_reason: str | None
    created_at: datetime


class JobsOut(ResponseModel):
    items: Annotated[list[JobOut], Field(max_length=500)]


class StaffJobsOut(JobsOut):
    """`total` counts every job the filter reaches, not just this page."""

    total: int


class JobCheckOut(RowOut):
    id: UUID
    kind: str
    result: str
    value: dict[str, Any] | None
    at: datetime


class JobChecksOut(ResponseModel):
    items: list[JobCheckOut]


class JobPhotoOut(RowOut):
    """A photo's record; where it is stored stays on the server."""

    id: UUID
    job_id: UUID
    kind: str
    sha256: str
    bytes: int
    content_type: str
    at: datetime


class JobPhotosOut(ResponseModel):
    items: list[JobPhotoOut]


class IdentifyOut(ResponseModel):
    command_id: int
    """Poll `GET /jobs/{job_id}/identify/{command_id}` until the unit answers."""


class IdentifyReplyOut(RowOut):
    status: str
    response: str | None
    created_at: datetime
    sent_at: datetime | None
    answered_at: datetime | None


class DeviceStatusOut(RowOut):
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
    speed: int | None = Field(description="km/h.")
    power_started_at: datetime | None
    ignition_started_at: datetime | None
    gps_started_at: datetime | None
    sim_started_at: datetime | None
    at: datetime
    """The database's clock, which the check windows are started on and measured against."""


class FixOut(RowOut):
    time: datetime
    lat: float
    lon: float
    sats: int
    ignition: int | None
    voltage_mv: int | None
    received_at: datetime | None
    speed: int | None = Field(description="km/h.")


class JobPositionsOut(ResponseModel):
    items: Annotated[list[FixOut], Field(max_length=500)]
    """Oldest first, at most 500; ask again with `since` set to the last `time` while a page is full."""


class WindowOut(RowOut):
    kind: WindowKind
    started_at: datetime
    ends_at: datetime


class CheckRunOut(ResponseModel):
    kind: CheckKind
    result: Literal["pass", "fail", "pending"]
    reason: str
    value: dict[str, Any]
    recorded: bool
    """False while pending: nothing is stored, so ask again until the window closes."""
    started_at: datetime | None
    ends_at: datetime | None
    """Both None for a by-hand kind (tamper, mounting)."""

    @classmethod
    def of(cls, run: CheckRun) -> Self:
        o, w = run.outcome, run.window
        return cls(
            kind=o.kind,
            result=o.result,
            reason=o.reason,
            value=o.value,
            recorded=run.check is not None,
            started_at=w.started_at if w else None,
            ends_at=w.ends_at if w else None,
        )


class ScanIn(StrictModel):
    imei: Imei


class ReturnIn(StrictModel):
    reason: Annotated[str, Field(min_length=1, max_length=200)]
    """Why the install could not be completed, as the office will read it."""


class CheckBeginIn(StrictModel):
    restart: bool = False
    """True opens the window again from now; otherwise an open window is kept."""


class PhoneFixIn(StrictModel):
    """Where the phone says it is. The server stamps when it arrived, so the phone sends no time."""

    lat: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
    lon: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
    accuracy_m: Annotated[float, Field(gt=0, le=100000, allow_inf_nan=False)]

    def position(self) -> PhonePosition:
        return PhonePosition(self.lat, self.lon, self.accuracy_m)


class CheckIn(StrictModel):
    """`result` only for tamper and mounting, `phone` only for gps; the server judges the window kinds."""

    phone: PhoneFixIn | None = None
    result: Literal["pass", "fail"] | None = None
