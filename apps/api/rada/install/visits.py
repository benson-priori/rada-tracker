"""The end of a technician's visit: activation when the install is done, or a return with a reason when it cannot be.
Either is one procedure call in its own transaction; once it has committed, no photo can be recorded for the job
again, so the photo files no record names are removed then. That tidy never
changes what the caller gets back, and a retry of the end tidies again."""

from uuid import UUID

from rada.install.models import Job
from rada.install.photos import JobPhotos
from rada.install.store import InstallStore


class Visits:
    def __init__(self, store: InstallStore, photos: JobPhotos):
        self.store = store
        self.photos = photos

    async def activate(self, actor: UUID, job: UUID) -> Job:
        live = await self.store.job_activate(actor, job)
        await self.photos.settle(actor, live)
        return live

    async def return_job(self, actor: UUID, job: UUID, reason: str) -> Job:
        ended = await self.store.job_return(actor, job, reason)
        await self.photos.settle(actor, ended)
        return ended
