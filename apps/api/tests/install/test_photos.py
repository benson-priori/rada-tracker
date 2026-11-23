"""`JobPhotos` over a store double: the type comes from the image's own bytes and only its pixels are kept, upright,
with no location or camera detail; a header declaring too many pixels is refused before any pixel is decoded, unless it
is a JPEG its decoder can decode smaller, and a file cut short is refused, not padded out; decoding runs on a worker
thread, a few at a time; the key comes from the job, the kind and the digest; nothing is written for a job that is not
the caller's or not in its checks; a store that is down records nothing; a file no record names is removed only once no
record can name it; a photo is read back only while its file still matches its record; and the 5 MiB cap is the same
number on the phone, in nginx and here."""

import asyncio
import hashlib
import io
import re
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import ExifTags, Image, ImageFile

from rada.adapters.objects import MemoryObjectStore, ObjectStoreUnavailable
from rada.api.routers.install import PHOTO_BODY
from rada.api.uploads import OVERHEAD
from rada.core.errors import Conflict, Invalid, NotFound
from rada.install.images import MAX_PIXELS, TooManyPixels, without_metadata
from rada.install.photos import DECODE_SLOTS, MAX_PHOTO_BYTES, JobPhotos, PhotoTooLarge, image_type
from tests.install.images import WIDE, jpeg, kept, noisy, png
from tests.ops.conftest import REPO
from tests.ops.nginx_conf import servers

ACTOR, JOB = uuid4(), uuid4()
JPEG = jpeg(b"unit")
PNG = png(b"unit")
RETAKEN = jpeg(b"retaken")


class Store:
    def __init__(self, status: str = "checks_running", visible: bool = True, refuse: str | None = None):
        self.status = status
        self.visible = visible
        self.refuse = refuse
        self.recorded: list = []
        self.listing_down = False

    async def job_get(self, actor, job):
        if not self.visible:
            raise NotFound("no such job", code="job_not_found")
        return SimpleNamespace(status=self.status)

    async def job_photo_record(self, actor, job, photo):
        if self.refuse:
            raise Conflict("refused", code=self.refuse)
        self.recorded = [p for p in self.recorded if p.kind != photo.kind] + [photo]
        return photo

    async def job_photos_list(self, actor, job):
        if self.listing_down:
            raise ConnectionError("the database is down")
        return list(self.recorded)


def photos(store: Store) -> tuple[JobPhotos, MemoryObjectStore]:
    objects = MemoryObjectStore()
    return JobPhotos(store, objects), objects  # type: ignore[arg-type]


@pytest.mark.parametrize("data,kind", [(JPEG, "image/jpeg"), (PNG, "image/png")])
def test_the_type_is_read_from_the_image_itself(data, kind):
    assert image_type(data) == kind


@pytest.mark.parametrize(
    "data", [b"", b"\xff\xd8", b"GIF89a" + b"\x00" * 10, b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"%PDF-1.7"]
)
def test_anything_but_a_jpeg_or_png_is_invalid_image(data):
    with pytest.raises(Invalid) as bad:
        image_type(data)
    assert (bad.value.http_status, bad.value.code) == (400, "invalid_image")


def test_an_image_over_the_cap_is_413():
    with pytest.raises(PhotoTooLarge) as big:
        image_type(JPEG[:4] + b"\x00" * MAX_PHOTO_BYTES)
    assert (big.value.http_status, big.value.code) == (413, "invalid_image")
    assert image_type(JPEG[:4] + b"\x00" * (MAX_PHOTO_BYTES - 4)) == "image/jpeg"


@pytest.mark.parametrize("image,kind", [(JPEG, "image/jpeg"), (PNG, "image/png")])
async def test_no_location_or_camera_detail_is_stored_and_the_picture_stays_upright(image, kind):
    assert Image.open(io.BytesIO(image)).getexif().get_ifd(ExifTags.IFD.GPSInfo)
    service, objects = photos(Store())
    stored = await service.upload(ACTOR, JOB, "before", image)
    data = await objects.get(stored.storage_key)
    assert stored.sha256 == hashlib.sha256(data).hexdigest() and stored.bytes == len(data)
    back = Image.open(io.BytesIO(data))
    assert (dict(back.getexif()), {"exif", "icc_profile", "xmp", "comment"} & set(back.info)) == ({}, set())
    assert (back.format, back.size) == (kind.split("/")[1].upper(), WIDE[::-1])


async def test_a_signature_on_bytes_that_do_not_decode_stores_nothing():
    service, objects = photos(Store())
    with pytest.raises(Invalid) as bad:
        await service.upload(ACTOR, JOB, "before", JPEG[:4] + b"\x00" * 100)
    assert (bad.value.http_status, bad.value.code) == (400, "invalid_image")
    assert await objects.keys(f"install/{JOB}/") == []


def test_a_header_declaring_too_many_pixels_is_refused_before_any_pixel_is_decoded(monkeypatch):
    out = io.BytesIO()
    Image.new("1", (6000, MAX_PIXELS // 6000 + 1)).save(out, "PNG")
    assert len(out.getvalue()) < 100_000, "a small file"

    def decoded(self):
        raise AssertionError("decoded")

    monkeypatch.setattr(ImageFile.ImageFile, "load", decoded)
    with pytest.raises(TooManyPixels, match="pixels"):
        without_metadata(out.getvalue(), "image/png")


async def test_a_bomb_stores_nothing():
    out = io.BytesIO()
    Image.new("1", (6000, MAX_PIXELS // 6000 + 1)).save(out, "PNG")
    service, objects = photos(Store())
    with pytest.raises(Invalid) as bad:
        await service.upload(ACTOR, JOB, "before", out.getvalue())
    assert (bad.value.code, await objects.keys(f"install/{JOB}/")) == ("image_too_detailed", [])
    assert "25 megapixels" in str(bad.value)


def test_a_jpeg_over_the_cap_is_decoded_and_kept_at_half_each_side():
    out = io.BytesIO()
    assert MAX_PIXELS < 6000 * 4200
    Image.new("L", (6000, 4200), 128).save(out, "JPEG")
    with Image.open(io.BytesIO(without_metadata(out.getvalue(), "image/jpeg"))) as kept_image:
        assert (kept_image.size, kept_image.mode) == ((3000, 2100), "RGB")


def test_a_jpeg_declaring_more_than_any_scale_brings_under_is_refused_from_its_header():
    out = io.BytesIO()
    Image.new("L", (8, 8)).save(out, "JPEG")
    data = bytearray(out.getvalue())
    frame = data.index(bytes([0xFF, 0xC0])) + 5
    data[frame : frame + 4] = (60000).to_bytes(2, "big") + (60000).to_bytes(2, "big")
    with pytest.raises(TooManyPixels):
        without_metadata(bytes(data), "image/jpeg")


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
async def test_a_file_cut_short_is_refused_not_padded_out(fmt):
    assert ImageFile.LOAD_TRUNCATED_IMAGES is False
    whole = noisy(fmt)
    service, objects = photos(Store())
    await service.upload(ACTOR, JOB, "before", whole)
    with pytest.raises(Invalid) as bad:
        await service.upload(ACTOR, JOB, "after", whole[: len(whole) * 3 // 4])
    assert bad.value.code == "invalid_image"
    assert [k.split("/")[-1].split("-")[0] for k in await objects.keys(f"install/{JOB}/")] == ["before"]


async def test_decoding_runs_off_the_event_loop_and_only_so_many_at_once(monkeypatch):
    loop_thread, threads, running, most = threading.get_ident(), set(), [0], [0]
    guard = threading.Lock()

    def decode(data, content_type):
        with guard:
            running[0] += 1
            most[0] = max(most[0], running[0])
        threads.add(threading.get_ident())
        time.sleep(0.05)
        with guard:
            running[0] -= 1
        return data

    monkeypatch.setattr("rada.install.photos.without_metadata", decode)
    service, _ = photos(Store())
    await asyncio.gather(*(service.upload(ACTOR, JOB, "before", jpeg(bytes([n]))) for n in range(5)))
    assert loop_thread not in threads
    assert most[0] == DECODE_SLOTS


async def test_the_key_is_the_job_the_kind_and_the_digest_so_a_retry_rewrites_one_object():
    store = Store()
    service, objects = photos(store)
    first = await service.upload(ACTOR, JOB, "before", JPEG)
    again = await service.upload(ACTOR, JOB, "before", JPEG)
    assert first == again and len(objects.objects) == 1
    assert re.fullmatch(rf"install/{JOB}/before-[0-9a-f]{{64}}\.jpg", first.storage_key)
    assert (first.kind, first.bytes, first.content_type) == ("before", len(kept(JPEG)), "image/jpeg")
    assert objects.objects[first.storage_key] == (kept(JPEG), "image/jpeg")
    png = await service.upload(ACTOR, JOB, "after", PNG)
    assert png.storage_key.endswith(".png") and png.sha256 != first.sha256


@pytest.mark.parametrize("status", ["scheduled", "live", "returned", "cancelled"])
async def test_nothing_is_written_for_a_job_whose_checks_are_not_running(status):
    store = Store(status)
    service, objects = photos(store)
    with pytest.raises(Conflict) as refused:
        await service.upload(ACTOR, JOB, "before", JPEG)
    assert refused.value.code == "job_state"
    assert (objects.objects, store.recorded) == ({}, [])


async def test_nothing_is_written_for_another_technicians_job():
    store = Store(visible=False)
    service, objects = photos(store)
    with pytest.raises(NotFound):
        await service.upload(ACTOR, JOB, "before", JPEG)
    assert (objects.objects, store.recorded) == ({}, [])


async def test_an_invalid_image_is_refused_before_the_job_is_read():
    store = Store(visible=False)
    service, objects = photos(store)
    with pytest.raises(Invalid):
        await service.upload(ACTOR, JOB, "before", b"not an image")
    assert objects.objects == {}


async def test_a_store_that_is_down_records_nothing():
    store = Store()
    service, objects = photos(store)
    objects.down = True
    with pytest.raises(ObjectStoreUnavailable):
        await service.upload(ACTOR, JOB, "before", JPEG)
    assert store.recorded == []


def test_the_cap_is_the_phones_and_nginx_lets_it_through_only_on_the_photo_route():
    images = (REPO / "apps" / "frontend" / "packages" / "api-client" / "src" / "images.ts").read_text("utf-8")
    assert "export const MAX_IMAGE_BYTES = 5 * 1024 * 1024;" in images
    assert MAX_PHOTO_BYTES == 5 * 1024 * 1024
    (server,) = servers("rada-api.conf")
    sizes = {}
    for words, children in server:
        if words[0] == "client_max_body_size":
            sizes["server"] = words[1]
        if words[:2] == ["location", "~"] and "photos" in words[2]:
            assert words[2] == f"^{PHOTO_BODY.path.pattern}$", "nginx and the API widen the same path"
            assert re.fullmatch(words[2], f"/jobs/{JOB}/photos")
            assert not re.fullmatch(words[2], f"/jobs/{JOB}/photos/x")
            sizes["photos"] = next(w[1] for w, _ in children if w[0] == "client_max_body_size")
    assert sizes == {"server": "256k", "photos": "6m"}
    assert PHOTO_BODY.max_bytes == MAX_PHOTO_BYTES + OVERHEAD <= 6 * 1024 * 1024


def ended(status: str = "live") -> SimpleNamespace:
    return SimpleNamespace(id=JOB, status=status)


async def test_a_record_refused_because_the_visit_ended_leaves_no_file_behind():
    store = Store()
    service, objects = photos(store)
    store.refuse = "job_state"
    with pytest.raises(Conflict) as refused:
        await service.upload(ACTOR, JOB, "before", JPEG)
    assert refused.value.code == "job_state"
    assert objects.objects == {}


async def test_a_file_a_record_names_is_never_removed_even_when_its_retry_is_refused():
    store = Store()
    service, objects = photos(store)
    kept = await service.upload(ACTOR, JOB, "before", JPEG)
    store.refuse = "job_state"
    with pytest.raises(Conflict):
        await service.upload(ACTOR, JOB, "before", JPEG)
    assert list(objects.objects) == [kept.storage_key]


async def test_a_photo_refused_as_another_kinds_waits_for_the_end_of_the_visit():
    store = Store()
    service, objects = photos(store)
    await service.upload(ACTOR, JOB, "before", JPEG)
    store.refuse = "photo_reused"
    with pytest.raises(Conflict):
        await service.upload(ACTOR, JOB, "after", JPEG)
    assert len(objects.objects) == 2, "a concurrent retry may still record it while the visit runs"


@pytest.mark.parametrize("status", ["live", "returned"])
async def test_settling_an_ended_visit_removes_every_file_no_record_names(status):
    store = Store()
    service, objects = photos(store)
    await service.upload(ACTOR, JOB, "before", JPEG)
    after = await service.upload(ACTOR, JOB, "after", PNG)
    before = await service.upload(ACTOR, JOB, "before", RETAKEN)
    store.refuse = "photo_reused"
    with pytest.raises(Conflict):
        await service.upload(ACTOR, JOB, "plate", PNG)
    other = f"install/{uuid4()}/before-{'c' * 64}.jpg"
    await objects.put(other, JPEG, "image/jpeg")
    assert len(objects.objects) == 5

    await service.settle(ACTOR, ended(status))  # type: ignore[arg-type]
    assert sorted(objects.objects) == sorted([before.storage_key, after.storage_key, other])
    await service.settle(ACTOR, ended(status))  # type: ignore[arg-type]
    assert len(objects.objects) == 3


async def test_a_running_visit_is_never_settled():
    store = Store()
    service, objects = photos(store)
    await service.upload(ACTOR, JOB, "before", JPEG)
    await service.upload(ACTOR, JOB, "before", RETAKEN)
    await service.settle(ACTOR, ended("checks_running"))  # type: ignore[arg-type]
    assert len(objects.objects) == 2


@pytest.mark.parametrize("down", ["objects", "database"])
async def test_a_settle_that_cannot_reach_its_stores_changes_nothing_and_says_so(down, caplog):
    store = Store()
    service, objects = photos(store)
    await service.upload(ACTOR, JOB, "before", JPEG)
    await service.upload(ACTOR, JOB, "before", RETAKEN)
    objects.down = down == "objects"
    store.listing_down = down == "database"
    await service.settle(ACTOR, ended())  # type: ignore[arg-type]
    objects.down = False
    assert len(objects.objects) == 2
    assert [r.job_id for r in caplog.records if getattr(r, "event", None) == "install.photos_forget_failed"] == [
        str(JOB)
    ]


async def test_the_office_reads_a_photo_back_only_while_it_matches_its_record(caplog):
    store = Store()
    service, objects = photos(store)
    before = await service.upload(ACTOR, JOB, "before", JPEG)
    after = await service.upload(ACTOR, JOB, "after", PNG)
    assert await service.file(ACTOR, JOB, "before") == (before, kept(JPEG))
    assert await service.file(ACTOR, JOB, "after") == (after, kept(PNG))
    with pytest.raises(NotFound) as none:
        await service.file(ACTOR, JOB, "plate")
    assert none.value.code == "photo_not_found"

    objects.objects[before.storage_key] = (JPEG + b"edited", "image/jpeg")
    del objects.objects[after.storage_key]
    for kind in ("before", "after"):
        with pytest.raises(NotFound) as lost:
            await service.file(ACTOR, JOB, kind)
        assert lost.value.code == "photo_file_missing"
    seen = [(r.event, r.kind) for r in caplog.records if getattr(r, "event", "").startswith("install.photo_file_")]
    assert seen == [("install.photo_file_changed", "before"), ("install.photo_file_missing", "after")]


async def test_a_store_that_is_down_serves_no_photo():
    store = Store()
    service, objects = photos(store)
    await service.upload(ACTOR, JOB, "before", JPEG)
    objects.down = True
    with pytest.raises(ObjectStoreUnavailable):
        await service.file(ACTOR, JOB, "before")
