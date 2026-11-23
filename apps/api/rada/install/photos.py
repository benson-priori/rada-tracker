"""A technician's installation photos. The image type is read from the image's own first bytes, never taken from the
phone, and what is stored is the image re-encoded from its pixels alone (`images.without_metadata`), so no location
or camera detail survives and the digest is of the stored bytes. The object key is made here from the job, the kind
and that digest, so a retried upload rewrites the same object and `install.job_photo_record`'s same-digest rule
makes the record a no-op. The job is read before anything is decoded or written, so no image is decoded or stored
for a job that is not the caller's or not in its checks; the procedure still decides both, in its own transaction.
Decoding runs on a worker thread, so the event loop keeps serving other requests, and at most `DECODE_SLOTS` decode
at once in a process, so a burst of large photos cannot take the API's memory.

An object no record names is removed only when no record can name it any more: once the visit is over (`settle`,
after activation or return), or when the record was refused because the visit ended while the image was being
written. A replaced photo, or one refused as another kind's, waits for the end of the visit, because until then a
concurrent retry may still record that very key."""

import asyncio
import hashlib
import logging
from typing import Literal
from uuid import UUID

from rada.adapters.objects import ObjectStore
from rada.core.errors import Conflict, Invalid, NotFound, RadaError
from rada.install.images import MAX_PIXELS, TooManyPixels, UnreadableImage, without_metadata
from rada.install.models import Job, JobPhoto, Photo, PhotoKind
from rada.install.store import InstallStore

MAX_PHOTO_BYTES = 5 * 1024 * 1024
"""The phone's own cap (`MAX_IMAGE_BYTES` in the frontend's api-client), well under the database's 20 MB."""
SIGNATURES: dict[bytes, Literal["image/jpeg", "image/png"]] = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
}
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png"}
REFUSED = "Use a JPEG or PNG photograph under 5 MB."
TOO_DETAILED = f"Set the camera to {MAX_PIXELS // 1_000_000} megapixels or less and take the photo again."
ENDED = frozenset({"live", "returned", "cancelled"})
DECODE_SLOTS = 2
log = logging.getLogger("rada.install.photos")


class PhotoTooLarge(RadaError):
    http_status = 413
    code = "invalid_image"


def image_type(data: bytes) -> Literal["image/jpeg", "image/png"]:
    if len(data) > MAX_PHOTO_BYTES:
        raise PhotoTooLarge(REFUSED)
    found = next((kind for magic, kind in SIGNATURES.items() if data.startswith(magic)), None)
    if found is None:
        raise Invalid(REFUSED, code="invalid_image")
    return found


def job_prefix(job: UUID) -> str:
    return f"install/{job}/"


def photo_key(job: UUID, kind: str, digest: str, content_type: str) -> str:
    return f"{job_prefix(job)}{kind}-{digest}.{EXTENSIONS[content_type]}"


class JobPhotos:
    def __init__(self, store: InstallStore, objects: ObjectStore):
        self.store = store
        self.objects = objects
        self._decoding = asyncio.Semaphore(DECODE_SLOTS)

    async def upload(self, actor: UUID, job: UUID, kind: PhotoKind, data: bytes) -> JobPhoto:
        content_type = image_type(data)
        current = await self.store.job_get(actor, job)
        if current.status != "checks_running":
            raise Conflict(f"the job is {current.status}", code="job_state")
        try:
            async with self._decoding:
                data = await asyncio.to_thread(without_metadata, data, content_type)
        except TooManyPixels as e:
            raise Invalid(TOO_DETAILED, code="image_too_detailed") from e
        except UnreadableImage as e:
            raise Invalid(REFUSED, code="invalid_image") from e
        digest = hashlib.sha256(data).hexdigest()
        key = photo_key(job, kind, digest, content_type)
        await self.objects.put(key, data, content_type)
        try:
            return await self.store.job_photo_record(actor, job, Photo(kind, key, digest, len(data), content_type))
        except Conflict as refused:
            if refused.code == "job_state":
                await self._forget(actor, job, [key])
            raise

    async def settle(self, actor: UUID, ended: Job) -> None:
        """Removes every object of a finished visit that no record names; a visit still running is left alone."""
        if ended.status in ENDED:
            await self._forget(actor, ended.id, None)

    async def _forget(self, actor: UUID, job: UUID, keys: list[str] | None) -> None:
        """Deletes those of `keys` (None: every object of the visit) that no record of the job names. Never raises,
        because the caller's own outcome stands: a store that is down leaves the files for the next settle, and the
        operator sees `install.photos_forget_failed`."""
        try:
            found = keys if keys is not None else await self.objects.keys(job_prefix(job))
            recorded = {p.storage_key for p in await self.store.job_photos_list(actor, job)}
            for key in found:
                if key not in recorded:
                    await self.objects.delete(key)
        except Exception as e:
            log.warning(
                "unrecorded photos not removed",
                extra={"event": "install.photos_forget_failed", "job_id": str(job), "error": type(e).__name__},
            )

    async def list(self, actor: UUID, job: UUID) -> list[JobPhoto]:
        return await self.store.job_photos_list(actor, job)

    async def file(self, actor: UUID, job: UUID, kind: PhotoKind) -> tuple[JobPhoto, bytes]:
        """The job's photo of `kind` and its image, served only while the image still hashes to the recorded digest.
        A record whose file is gone or changed is `photo_file_missing`, and the operator sees which."""
        photo = next((p for p in await self.store.job_photos_list(actor, job) if p.kind == kind), None)
        if photo is None:
            raise NotFound(f"the job has no {kind} photo", code="photo_not_found")
        data = await self.objects.get(photo.storage_key)
        if data is None or hashlib.sha256(data).hexdigest() != photo.sha256:
            fault = "missing" if data is None else "changed"
            log.error(
                "a recorded photo cannot be served",
                extra={"event": f"install.photo_file_{fault}", "job_id": str(job), "kind": kind},
            )
            raise NotFound(f"the {kind} photo's file is not in the store", code="photo_file_missing")
        return photo, data
