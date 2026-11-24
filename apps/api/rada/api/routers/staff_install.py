"""The office's view of install jobs: every technician's jobs and their photos, for staff with `technicians_view`,
and the return of a visit that cannot be completed, for staff with `technicians_edit`. A
technician's own list is `/jobs`, which staff never call."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime

from rada.api.models_install import JobOut, JobPhotoOut, JobPhotosOut, ReturnIn, StaffJobsOut
from rada.api.paging import Offset, TrackerSearch
from rada.api.security.deps import current_actor, rate_limited, requires
from rada.api.services import Services, services
from rada.identity.actor import Actor
from rada.install.models import JobFilter, JobStatus, PhotoKind
from rada.install.photos import EXTENSIONS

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


@router.post("/{job_id}/return", response_model=JobOut, dependencies=[Depends(requires("technicians_edit"))])
async def staff_job_return(
    job_id: UUID, body: ReturnIn, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> JobOut:
    """Ends any technician's scheduled or running visit with a reason, as `/jobs/{job_id}/return` does for the
    technician: for a visit the technician cannot end from the phone."""
    return JobOut.of(await svc.visits.return_job(actor.user_id, job_id, body.reason))


@router.get("/{job_id}/photos", response_model=JobPhotosOut)
async def staff_photos_list(
    job_id: UUID, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> JobPhotosOut:
    """Any technician's job's photos, newest first: one per kind, the latest upload of each."""
    return JobPhotosOut(items=[JobPhotoOut.of(p) for p in await svc.photos.list(actor.user_id, job_id)])


PHOTO_FILE: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "The image, as an attachment.",
        "content": {t: {"schema": {"type": "string", "format": "binary"}} for t in EXTENSIONS},
    }
}


@router.get("/{job_id}/photos/{kind}", response_class=Response, responses=PHOTO_FILE)
async def staff_photo_file(
    job_id: UUID, kind: PhotoKind, actor: Actor = Depends(current_actor), svc: Services = Depends(services)
) -> Response:
    """The job's photo of `kind` as an attachment of its stored type, served only while it still matches its
    recorded `sha256`. A kind the job has no photo of is 404 `photo_not_found`; a file gone from the store is 404
    `photo_file_missing`."""
    photo, data = await svc.photos.file(actor.user_id, job_id, kind)
    name = f"{kind}-{job_id}.{EXTENSIONS[photo.content_type]}"
    return Response(
        data, media_type=photo.content_type, headers={"content-disposition": f'attachment; filename="{name}"'}
    )
