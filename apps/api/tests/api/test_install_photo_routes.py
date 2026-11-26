"""A technician's photo and activation routes over the database: before and after photos stored once however often
the phone retries, typed by their own bytes and never by the phone, refused whole when they are anything but one
small JPEG or PNG; another technician's job answers like one that does not exist and nothing is stored for it; staff
and fleet members are refused; activation goes live only on the database's own evidence rule, idempotently, leaving
only the files of the photos it went live on, and only behind a step-up the phone makes with its device secret; and the
office reads any job's photos back as attachments, only while each file still matches its record."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from rada.api.uploads import OVERHEAD
from rada.devices.pg_store import PgDeviceStore
from rada.fleet.store import FleetStore
from rada.identity.tokens import new_token, token_hash
from rada.install.photos import MAX_PHOTO_BYTES
from tests.api.test_install_routes import WINDOWS, technician
from tests.api.world import BOOTSTRAP, World, invalid, member, refused, sign_in, staff
from tests.fleet.test_fleet_pg import ALPHA, digits
from tests.install.images import jpeg, kept, png
from tests.install.test_install_pg import assigned_job, report, scanned_job

PUBLIC = {"id", "job_id", "kind", "sha256", "bytes", "content_type", "at"}
BOUNDARY = "rada-test-boundary"


def upload(world: World, job, kind: str, image: bytes, **extra):
    return world.client.post(
        f"/jobs/{job}/photos", params={"kind": kind}, files={"file": ("photo.bin", image, "text/html")}, **extra
    )


def stored(world: World) -> dict:
    return world.app.state.services.photos.objects.objects


async def pass_checks(world: World, listener_db, job: UUID, imei: str) -> None:
    c = world.client
    for kind in WINDOWS:
        assert (await c.post(f"/jobs/{job}/checks/{kind}/begin", json={})).status_code == 200
    now = datetime.now(UTC)
    cycle = [report(now - timedelta(seconds=s), ignition) for s, ignition in ((3, 0), (2, 1), (1, 0))]
    await PgDeviceStore(listener_db).ingest_batch(imei, "test", b"", cycle)
    await listener_db.call_value("devices.attest_sim", imei, "89254021" + digits(11))
    phone = {"lat": ALPHA[0], "lon": ALPHA[1], "accuracy_m": 10}
    for kind in WINDOWS:
        run = (await c.post(f"/jobs/{job}/checks/{kind}", json={"phone": phone} if kind == "gps" else {})).json()
        assert (run["result"], run["recorded"]) == ("pass", True), run


async def ready_to_go_live(world: World, api_db, listener_db, admin) -> tuple[UUID, UUID, str]:
    """A scanned job with every check passed, both photos and its vehicle: all activation needs but the step-up."""
    _, owner, tenant, tech, job, imei, plate = await scanned_job(api_db, admin)
    world.act_as(technician(tech))
    await pass_checks(world, listener_db, job, imei)
    for kind in ("before", "after"):
        assert (await upload(world, job, kind, jpeg(kind.encode()))).status_code == 200
    await FleetStore(api_db).vehicle_create(owner, tenant, plate)
    return tech, job, imei


async def phone_secret(admin, tech: UUID) -> tuple[UUID, str]:
    """The technician's seeded phone, holding a device secret made for this test as the app keeps it."""
    secret = new_token("ds")
    device = await admin.fetchval(
        "update identity.devices set secret_hash = $2 where user_id = $1 and status = 'active' returning id",
        tech,
        token_hash(secret),
    )
    return device, secret


async def test_a_technician_uploads_before_and_after_once_however_often_the_phone_retries(world: World, api_db, admin):
    _, _, _, tech, job, _, _ = await scanned_job(api_db, admin)
    world.act_as(technician(tech))

    first = await upload(world, job, "before", jpeg(b"one"))
    assert first.status_code == 200, first.text
    before = first.json()
    assert before.keys() == PUBLIC, "the storage key stays on the server"
    assert (before["job_id"], before["kind"], before["content_type"]) == (str(job), "before", "image/jpeg")
    assert before["bytes"] == len(kept(jpeg(b"one")))
    assert (await upload(world, job, "before", jpeg(b"one"))).json() == before
    assert len(stored(world)) == 1
    ((key, (data, kind)),) = stored(world).items()
    assert (key, data, kind) == (f"install/{job}/before-{before['sha256']}.jpg", kept(jpeg(b"one")), "image/jpeg")

    refused(await upload(world, job, "after", jpeg(b"one")), 409, "photo_reused")
    after = (await upload(world, job, "after", png(b"two"))).json()
    assert (after["kind"], after["content_type"]) == ("after", "image/png")
    replaced = (await upload(world, job, "before", jpeg(b"three"))).json()
    assert replaced["sha256"] != before["sha256"]

    listed = (await world.client.get(f"/jobs/{job}/photos")).json()["items"]
    assert all(p.keys() == PUBLIC for p in listed)
    assert {p["kind"]: p["sha256"] for p in listed} == {"before": replaced["sha256"], "after": after["sha256"]}
    assert listed[0]["at"] >= listed[1]["at"], "newest first"


async def test_anything_but_one_small_jpeg_or_png_is_refused_and_nothing_is_stored(world: World, api_db, admin):
    _, _, _, tech, job, _, _ = await scanned_job(api_db, admin)
    world.act_as(technician(tech))
    c = world.client
    url = f"/jobs/{job}/photos"

    refused(await upload(world, job, "before", b"GIF89a" + b"\x00" * 32), 400, "invalid_image")
    refused(await upload(world, job, "before", b""), 400, "invalid_image")
    refused(await upload(world, job, "before", b"<svg xmlns='http://www.w3.org/2000/svg'/>"), 400, "invalid_image")
    refused(await upload(world, job, "before", jpeg(b"x"), data={"storage_key": "../../x"}), 400, "invalid_image")
    two = [("file", ("a.jpg", jpeg(b"a"), "image/jpeg")), ("file", ("b.jpg", jpeg(b"b"), "image/jpeg"))]
    refused(await c.post(url, params={"kind": "before"}, files=two), 400, "invalid_image")
    named = {"photo": ("a.jpg", jpeg(b"a"), "image/jpeg")}
    refused(await c.post(url, params={"kind": "before"}, files=named), 400, "invalid_image")
    refused(
        await c.post(url, params={"kind": "before"}, json={"file": "data:image/jpeg;base64,/9j/"}), 400, "invalid_image"
    )
    invalid(await c.post(url, files={"file": ("a.jpg", jpeg(b"a"), "image/jpeg")}), "query.kind", "missing")
    invalid(await upload(world, job, "selfie", jpeg(b"a")), "query.kind", "literal_error")

    over = jpeg(b"big") + b"\x00" * (MAX_PHOTO_BYTES + OVERHEAD)
    refused(await upload(world, job, "before", over), 413, "payload_too_large")

    async def chunked():
        yield f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="a.jpg"\r\n\r\n'.encode()
        yield jpeg(b"stream")
        for _ in range(6):
            yield b"\x00" * (1024 * 1024)
        yield f"\r\n--{BOUNDARY}--\r\n".encode()

    streamed = await c.post(
        url,
        params={"kind": "before"},
        content=chunked(),
        headers={"content-type": f"multipart/form-data; boundary={BOUNDARY}"},
    )
    assert streamed.status_code == 413, streamed.text
    just_over = jpeg(b"edge") + b"\x00" * (MAX_PHOTO_BYTES - len(jpeg(b"edge")) + 1)
    refused(await upload(world, job, "before", just_over), 413, "invalid_image")

    assert stored(world) == {}
    assert (await c.get(url)).json()["items"] == []

    exact = jpeg(b"edge") + b"\x00" * (MAX_PHOTO_BYTES - len(jpeg(b"edge")))
    assert (await upload(world, job, "before", exact)).status_code == 200


async def test_the_body_cap_is_wider_only_on_the_photo_upload(world: World, api_db, admin):
    _, _, _, tech, job, imei, _ = await scanned_job(api_db, admin)
    world.act_as(technician(tech))
    padded = {"imei": imei, "pad": "x" * 300_000}
    refused(await world.client.post(f"/jobs/{job}/scan", json=padded), 413, "payload_too_large")
    refused(await world.client.post(f"/jobs/{job}/activate", content=b"x" * 300_000), 413, "payload_too_large")


async def test_a_job_whose_checks_are_not_running_takes_no_photo(world: World, api_db, admin):
    _, _, _, tech, job, _, _ = await assigned_job(api_db, admin)
    world.act_as(technician(tech))
    refused(await upload(world, job, "before", jpeg(b"early")), 409, "job_state")
    assert stored(world) == {}


async def test_another_technicians_job_is_the_same_404_and_stores_nothing(world: World, api_db, admin):
    _, owner, tenant, tech, job, _, _ = await scanned_job(api_db, admin)
    other = await api_db.call_value(
        "identity.user_create", BOOTSTRAP, "technician", f"+2547{digits(8)}", None, "Fundi Two", "contractor"
    )
    world.act_as(technician(other, step_up=True))

    def body(r) -> dict:
        refused(r, 404, "job_not_found")
        return {k: v for k, v in r.json()["error"].items() if k != "request_id"}

    unknown = uuid4()
    assert body(await world.client.get(f"/jobs/{job}/photos")) == body(
        await world.client.get(f"/jobs/{unknown}/photos")
    )
    assert body(await upload(world, job, "before", jpeg(b"theirs"))) == body(
        await upload(world, unknown, "before", jpeg(b"theirs"))
    )
    assert body(await world.client.post(f"/jobs/{job}/activate")) == body(
        await world.client.post(f"/jobs/{unknown}/activate")
    )
    assert stored(world) == {}

    for actor in (staff(BOOTSTRAP, "super", step_up=True), member(owner, tenant, "owner")):
        world.act_as(actor)
        refused(await world.client.get(f"/jobs/{job}/photos"), 403, "permission_denied")
        refused(await upload(world, job, "before", jpeg(b"office")), 403, "permission_denied")
        refused(await world.client.post(f"/jobs/{job}/activate"), 403, "permission_denied")
    assert stored(world) == {}


async def test_activation_goes_live_only_on_the_databases_evidence_and_a_retry_is_safe(
    world: World, api_db, listener_db, admin
):
    _, owner, tenant, tech, job, imei, plate = await scanned_job(api_db, admin)
    world.act_as(technician(tech, step_up=True))
    c = world.client

    refused(await c.post(f"/jobs/{job}/activate"), 409, "checks_incomplete")
    await pass_checks(world, listener_db, job, imei)

    refused(await c.post(f"/jobs/{job}/activate"), 409, "photos_missing")
    assert (await upload(world, job, "before", jpeg(b"blurred"))).status_code == 200
    before = (await upload(world, job, "before", jpeg(b"before"))).json()
    refused(await c.post(f"/jobs/{job}/activate"), 409, "photos_missing")
    refused(await upload(world, job, "after", jpeg(b"before")), 409, "photo_reused")
    after = (await upload(world, job, "after", jpeg(b"after"))).json()
    assert len(stored(world)) == 4, "a replaced or refused photo waits for the end of the visit"

    await FleetStore(api_db).vehicle_create(owner, tenant, plate)
    live = await c.post(f"/jobs/{job}/activate")
    assert live.status_code == 200, live.text
    assert (live.json()["status"], live.json()["imei"]) == ("live", imei) and live.json()["activated_at"]
    assert not {"tenant_id", "technician_id", "request_id", "vehicle_id"} & live.json().keys()
    assert (await c.post(f"/jobs/{job}/activate")).json() == live.json()

    refused(await upload(world, job, "before", jpeg(b"late")), 409, "job_state")
    assert sorted(stored(world)) == sorted(f"install/{job}/{p['kind']}-{p['sha256']}.jpg" for p in (before, after)), (
        "once live, only the recorded photos' files are left"
    )


async def test_activation_without_a_step_up_is_refused_and_the_job_stays_as_it_was(
    world: World, api_db, listener_db, admin
):
    _, job, _ = await ready_to_go_live(world, api_db, listener_db, admin)
    c = world.client
    was = (await c.get(f"/jobs/{job}")).json()
    assert (was["status"], was["activated_at"]) == ("checks_running", None)
    files = dict(stored(world))

    refused(await c.post(f"/jobs/{job}/activate"), 403, "step_up_required")
    assert (await c.get(f"/jobs/{job}")).json() == was
    assert stored(world) == files


async def test_the_phone_steps_up_with_its_device_secret_and_activation_goes_live(
    world: World, api_db, listener_db, admin
):
    tech, job, imei = await ready_to_go_live(world, api_db, listener_db, admin)
    device, secret = await phone_secret(admin, tech)
    email = f"tech-{uuid4().hex[:12]}@rada.example"
    await admin.execute("update identity.users set email = $1 where id = $2", email, tech)
    world.act_as(None)
    auth = await sign_in(world, email, client="mobile", device_id=str(device), device_secret=secret)
    c = world.client

    refused(await c.post(f"/jobs/{job}/activate", headers=auth), 403, "step_up_required")
    wrong = {"method": "device", "device_secret": new_token("ds")}
    refused(await c.post("/auth/step-up", json=wrong, headers=auth), 401, "invalid_device")
    refused(await c.post(f"/jobs/{job}/activate", headers=auth), 403, "step_up_required")

    grant = await c.post("/auth/step-up", json={"method": "device", "device_secret": secret}, headers=auth)
    assert grant.status_code == 200, grant.text
    live = await c.post(f"/jobs/{job}/activate", headers=auth)
    assert live.status_code == 200, live.text
    assert (live.json()["status"], live.json()["imei"]) == ("live", imei) and live.json()["activated_at"]


async def test_the_office_views_any_jobs_photos_as_attachments_that_match_their_records(world: World, api_db, admin):
    _, owner, tenant, tech, job, _, _ = await scanned_job(api_db, admin)
    world.act_as(technician(tech))
    before = (await upload(world, job, "before", jpeg(b"office"))).json()
    after = (await upload(world, job, "after", png(b"office"))).json()
    mine = (await world.client.get(f"/jobs/{job}/photos")).json()

    world.act_as(staff(BOOTSTRAP, "ops"))
    c = world.client
    assert (await c.get(f"/staff/jobs/{job}/photos")).json() == mine
    for photo, image, kind in ((before, jpeg(b"office"), "image/jpeg"), (after, png(b"office"), "image/png")):
        r = await c.get(f"/staff/jobs/{job}/photos/{photo['kind']}")
        assert r.status_code == 200, r.text
        assert (r.content, r.headers["content-type"]) == (kept(image), kind)
        extension = "jpg" if kind == "image/jpeg" else "png"
        assert r.headers["content-disposition"] == f'attachment; filename="{photo["kind"]}-{job}.{extension}"'
        assert (r.headers["x-content-type-options"], r.headers["cache-control"]) == ("nosniff", "no-store")
        assert r.headers["content-security-policy"].startswith("default-src 'none'")

    refused(await c.get(f"/staff/jobs/{job}/photos/plate"), 404, "photo_not_found")
    invalid(await c.get(f"/staff/jobs/{job}/photos/selfie"), "path.kind", "literal_error")
    refused(await c.get(f"/staff/jobs/{uuid4()}/photos/before"), 404, "job_not_found")
    refused(await c.get(f"/staff/jobs/{uuid4()}/photos"), 404, "job_not_found")

    key = f"install/{job}/before-{before['sha256']}.jpg"
    stored(world)[key] = (jpeg(b"edited"), "image/jpeg")
    refused(await c.get(f"/staff/jobs/{job}/photos/before"), 404, "photo_file_missing")
    del stored(world)[key]
    refused(await c.get(f"/staff/jobs/{job}/photos/before"), 404, "photo_file_missing")

    for actor in (staff(BOOTSTRAP, "finance"), technician(tech), member(owner, tenant, "owner")):
        world.act_as(actor)
        refused(await world.client.get(f"/staff/jobs/{job}/photos"), 403, "permission_denied")
        refused(await world.client.get(f"/staff/jobs/{job}/photos/after"), 403, "permission_denied")
