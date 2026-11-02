"""The office's view of install jobs: every technician's jobs, for staff with `technicians_view`. A technician's own
list is `/jobs`, which staff never call."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from rada.api.models_install import JobOut, JobsOut
from rada.api.security.deps import current_actor, rate_limited, requires
from rada.api.services import Services, services
from rada.identity.actor import Actor
from rada.install.models import JobFilter, JobStatus

router = APIRouter(
    prefix="/staff/jobs",
    tags=["install"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("technicians_view"))],
)


@router.get("", response_model=JobsOut)
async def staff_jobs_list(
    status: JobStatus | None = None,
    technician_id: UUID | None = None,
    since: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    until: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    limit: Annotated[int | None, Query(ge=1, le=500)] = None,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> JobsOut:
    """Every technician's jobs, soonest scheduled first, 100 when `limit` is unset; `technician_id` narrows to one
    technician, and `from` and `to` bound `scheduled_for` (from inclusive, to exclusive)."""
    found = await svc.install.jobs_list(
        actor.user_id,
        JobFilter(status=status, technician_id=technician_id, since=since, until=until, limit=limit),
    )
    return JobsOut(items=[JobOut.of(j) for j in found])
