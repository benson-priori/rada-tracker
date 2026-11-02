"""A technician's own install jobs: the list, one job and its checks, the scan of the unit, its identify and the
poll, the unit's status and positions, and the field checks. Reads take `jobs_mine` and writes `jobs_execute`; the
procedures admit only the job's technician, so another technician's job is `job_not_found`, the same as one that
does not exist. The check windows run on the database's clock, and the server judges every window kind."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from pydantic import AwareDatetime

from rada.api.models_install import (
    CheckBeginIn,
    CheckIn,
    CheckRunOut,
    DeviceStatusOut,
    FixOut,
    IdentifyOut,
    IdentifyReplyOut,
    JobCheckOut,
    JobChecksOut,
    JobOut,
    JobPositionsOut,
    JobsOut,
    ScanIn,
    WindowOut,
)
from rada.api.security.deps import current_actor, rate_limited, requires
from rada.api.services import Services, services
from rada.identity.actor import Actor
from rada.install.models import CheckKind, JobFilter, JobStatus, WindowKind

router = APIRouter(prefix="/jobs", tags=["install"], dependencies=[Depends(rate_limited("api"))])
MINE = [Depends(requires("jobs_mine"))]
EXECUTE = [Depends(requires("jobs_execute"))]


@router.get("", response_model=JobsOut, dependencies=MINE)
async def jobs_list(
    status: JobStatus | None = None,
    since: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    until: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    limit: Annotated[int | None, Query(ge=1, le=500)] = None,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> JobsOut:
    """The signed-in technician's jobs, soonest scheduled first, 100 when `limit` is unset; `from` and `to` bound
    `scheduled_for` (from inclusive, to exclusive)."""
    found = await svc.install.jobs_list(actor.user_id, JobFilter(status=status, since=since, until=until, limit=limit))
    return JobsOut(items=[JobOut.of(j) for j in found])


@router.get("/{job_id}", response_model=JobOut, dependencies=MINE)
async def job_get(job_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)) -> JobOut:
    return JobOut.of(await svc.install.job_get(actor.user_id, job_id))


@router.get("/{job_id}/checks", response_model=JobChecksOut, dependencies=MINE)
async def checks_list(
    job_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> JobChecksOut:
    """Every recorded check, newest first."""
    return JobChecksOut(items=[JobCheckOut.of(c) for c in await svc.install.job_checks_list(actor.user_id, job_id)])


@router.post("/{job_id}/scan", response_model=JobOut, dependencies=[Depends(rate_limited("job_scan")), *EXECUTE])
async def job_scan(
    job_id: UUID, body: ScanIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> JobOut:
    """Binds the scanned unit to the job and starts its checks. A unit that cannot be fitted is refused with why:
    `device_unknown` (also a unit another fleet holds), `device_retired`, `device_faulty`, `device_installed` or
    `device_on_other_job` (409)."""
    return JobOut.of(await svc.install.job_scan(actor.user_id, job_id, body.imei))


@router.post(
    "/{job_id}/identify",
    status_code=202,
    response_model=IdentifyOut,
    dependencies=[Depends(rate_limited("job_identify")), *EXECUTE],
)
async def job_identify(
    job_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> IdentifyOut:
    """Asks the job's unit who it is; a queued identify of the same technician is reused."""
    return IdentifyOut(command_id=await svc.install.job_identify(actor.user_id, job_id))


@router.get("/{job_id}/identify/{command_id}", response_model=IdentifyReplyOut, dependencies=MINE)
async def identify_get(
    job_id: UUID,
    command_id: Annotated[int, Path(ge=1)],
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> IdentifyReplyOut:
    return IdentifyReplyOut.of(await svc.install.job_identify_get(actor.user_id, job_id, command_id))


@router.get("/{job_id}/device-status", response_model=DeviceStatusOut, dependencies=MINE)
async def device_status(
    job_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> DeviceStatusOut:
    return DeviceStatusOut.of(await svc.install.job_device_status(actor.user_id, job_id))


@router.get("/{job_id}/positions", response_model=JobPositionsOut, dependencies=MINE)
async def positions(
    job_id: UUID,
    since: AwareDatetime | None = None,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> JobPositionsOut:
    """The unit's reports after `since`, oldest first, at most 500."""
    found = await svc.install.job_positions(actor.user_id, job_id, since)
    return JobPositionsOut(items=[FixOut.of(f) for f in found])


@router.post("/{job_id}/checks/{kind}/begin", response_model=WindowOut, dependencies=EXECUTE)
async def check_begin(
    job_id: UUID,
    kind: WindowKind,
    body: CheckBeginIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> WindowOut:
    """Opens the kind's window on the database's clock, or returns the open one unless `restart`."""
    return WindowOut.of(await svc.field_checks.begin(actor.user_id, job_id, kind, restart=body.restart))


@router.post("/{job_id}/checks/{kind}", response_model=CheckRunOut, dependencies=EXECUTE)
async def check_run(
    job_id: UUID,
    kind: CheckKind,
    body: CheckIn,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> CheckRunOut:
    """Judges a window kind from the unit's own reports, with the phone's position for gps, and records a pass or a
    fail; pending comes back unrecorded until the window closes. Tamper and mounting record the stated `result`.
    A window not yet begun is 409 `check_not_begun`; a result or phone where the kind takes none is 400
    `check_input_invalid`."""
    phone = body.phone.position() if body.phone else None
    run = await svc.field_checks.run(actor.user_id, job_id, kind, phone=phone, result=body.result)
    return CheckRunOut.of(run)
