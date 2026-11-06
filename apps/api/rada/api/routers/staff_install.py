"""The office's view of install jobs: every technician's jobs, for staff with `technicians_view`. A technician's own
list is `/jobs`, which staff never call."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from rada.api.models_install import JobOut, StaffJobsOut
from rada.api.paging import Offset, TrackerSearch
from rada.api.security.deps import current_actor, rate_limited, requires
from rada.api.services import Services, services
from rada.identity.actor import Actor
from rada.install.models import JobFilter, JobStatus

router = APIRouter(
    prefix="/staff/jobs",
    tags=["install"],
    dependencies=[Depends(rate_limited("api")), Depends(requires("technicians_view"))],
)


@router.get("", response_model=StaffJobsOut)
async def staff_jobs_list(
    status: JobStatus | None = None,
    technician_id: UUID | None = None,
    since: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    until: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    q: TrackerSearch = None,
    limit: Annotated[int | None, Query(ge=1, le=500)] = None,
    offset: Offset = 0,
    actor: Actor = Depends(current_actor),
    svc: Services = Depends(services),
) -> StaffJobsOut:
    """One page of every technician's jobs, soonest scheduled first, 100 when `limit` is unset, with how many there are
    in all; `technician_id` narrows to one technician, and `from` and `to` bound `scheduled_for` (from inclusive, to
    exclusive)."""
    chosen = JobFilter(
        status=status, technician_id=technician_id, since=since, until=until, q=q, limit=limit, offset=offset
    )
    found = await svc.install.jobs_list(actor.user_id, chosen)
    total = await svc.install.jobs_count(actor.user_id, chosen)
    return StaffJobsOut(items=[JobOut.of(j) for j in found], total=total)
