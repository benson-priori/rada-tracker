from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_rows, jsonb
from rada.install.checks import CheckOutcome, TrackerFix
from rada.install.models import (
    EVERY_TENANT,
    IdentifyReply,
    InstallRequest,
    Job,
    JobCheck,
    JobDeviceStatus,
    JobFilter,
    JobPhoto,
    Photo,
    Reach,
    RequestFilter,
    Technician,
    WindowKind,
)


class InstallStore:
    """The `rada_api` install procedures. A technician is never a tenant member, so job calls take no tenant."""

    def __init__(self, db: Db):
        self.db = db

    async def request_create(
        self, actor: UUID, tenant: UUID, plate: str, contact_phone: str, notes: str | None = None
    ) -> InstallRequest:
        row = await self.db.call_one("install.request_create", actor, tenant, plate, contact_phone, notes)
        return from_row(InstallRequest, row)

    async def requests_list(
        self, actor: UUID, tenant: UUID | None = None, filter: RequestFilter | None = None
    ) -> list[InstallRequest]:
        return from_rows(InstallRequest, await self.db.call("install.requests_list", actor, tenant, jsonb(filter)))

    async def request_cancel(self, actor: UUID, tenant: UUID | None, request: UUID) -> bool:
        return bool(await self.db.call_value("install.request_cancel", actor, tenant, request))

    async def technician_upsert(
        self,
        actor: UUID,
        user: UUID,
        employer: str,
        *,
        fleets_allowed: Sequence[UUID] | Reach,
        active: bool,
    ) -> Technician:
        """A full replace, so every field is stated: an omitted fleet list would widen the technician to every
        tenant and an omitted flag would reactivate them. No fleets at all is `active=False`; the procedure refuses
        an empty list (`fleets_invalid`)."""
        fleets = None if fleets_allowed is EVERY_TENANT else list(fleets_allowed)
        row = await self.db.call_one("install.technician_upsert", actor, user, employer, fleets, active)
        return from_row(Technician, row)

    async def technicians_list(self, actor: UUID, active: bool = True) -> list[Technician]:
        return from_rows(Technician, await self.db.call("install.technicians_list", actor, active))

    async def job_create(self, actor: UUID, request: UUID, technician: UUID, scheduled_for: datetime) -> Job:
        return from_row(Job, await self.db.call_one("install.job_create", actor, request, technician, scheduled_for))

    async def job_cancel(self, actor: UUID, job: UUID, reason: str) -> bool:
        return bool(await self.db.call_value("install.job_cancel", actor, job, reason))

    async def jobs_list(self, actor: UUID, filter: JobFilter | None = None) -> list[Job]:
        body = jsonb(filter.as_json()) if filter else jsonb()
        return from_rows(Job, await self.db.call("install.jobs_list", actor, body))

    async def jobs_count(self, actor: UUID, filter: JobFilter | None = None) -> int:
        body = jsonb(filter.as_json()) if filter else jsonb()
        return int(await self.db.call_value("install.jobs_count", actor, body))

    async def job_get(self, actor: UUID, job: UUID) -> Job:
        return from_row(Job, await self.db.call_one("install.job_get", actor, job))

    async def job_scan(self, actor: UUID, job: UUID, imei: str) -> Job:
        return from_row(Job, await self.db.call_one("install.job_scan", actor, job, imei))

    async def job_identify(self, actor: UUID, job: UUID) -> int:
        return int(await self.db.call_value("install.job_identify", actor, job))

    async def job_identify_get(self, actor: UUID, job: UUID, command_id: int) -> IdentifyReply:
        """The reply to this job's identify; any other command id is `command_not_found`."""
        return from_row(IdentifyReply, await self.db.call_one("install.job_identify_get", actor, job, command_id))

    async def job_check_begin(self, actor: UUID, job: UUID, kind: WindowKind, *, restart: bool) -> datetime:
        """The window's start on the database's clock. A repeat returns the stored start; `restart` moves it to now
        and drops the check recorded in the old window."""
        return await self.db.call_value("install.job_check_begin", actor, job, kind, restart)

    async def job_device_status(self, actor: UUID, job: UUID) -> JobDeviceStatus:
        return from_row(JobDeviceStatus, await self.db.call_one("install.job_device_status", actor, job))

    async def job_positions(self, actor: UUID, job: UUID, since: datetime | None = None) -> list[TrackerFix]:
        """At most the last 15 minutes and about 500 rows, oldest first; page on the last `time`."""
        return from_rows(TrackerFix, await self.db.call("install.job_positions", actor, job, since))

    async def job_record_check(self, actor: UUID, job: UUID, outcome: CheckOutcome) -> JobCheck:
        row = await self.db.call_one("install.job_record_check", actor, job, *outcome.args())
        return from_row(JobCheck, row)

    async def job_photo_record(self, actor: UUID, job: UUID, photo: Photo) -> JobPhoto:
        row = await self.db.call_one(
            "install.job_photo_record",
            actor,
            job,
            photo.kind,
            photo.storage_key,
            photo.sha256,
            photo.bytes,
            photo.content_type,
        )
        return from_row(JobPhoto, row)

    async def job_activate(self, actor: UUID, job: UUID) -> Job:
        return from_row(Job, await self.db.call_one("install.job_activate", actor, job))

    async def job_return(self, actor: UUID, job: UUID, reason: str) -> Job:
        return from_row(Job, await self.db.call_one("install.job_return", actor, job, reason))

    async def job_checks_list(self, actor: UUID, job: UUID) -> list[JobCheck]:
        return from_rows(JobCheck, await self.db.call("install.job_checks_list", actor, job))

    async def job_photos_list(self, actor: UUID, job: UUID) -> list[JobPhoto]:
        return from_rows(JobPhoto, await self.db.call("install.job_photos_list", actor, job))
