"""The end of a visit whose install cannot be completed, over the database: the technician returns their own job with a
reason, idempotently, keeping its recorded photos for the office; the reason is checked before the database sees it;
another technician's job answers like one that does not exist; and the office returns any technician's job, only with
`technicians_edit`."""

from uuid import uuid4

from tests.api.test_install_photo_routes import stored, upload
from tests.api.test_install_routes import technician
from tests.api.world import BOOTSTRAP, World, invalid, member, refused, staff
from tests.fleet.test_fleet_pg import digits
from tests.install.images import jpeg
from tests.install.test_install_pg import assigned_job, scanned_job


async def test_a_technician_returns_their_job_with_a_reason_and_a_retry_is_safe(world: World, api_db, admin):
    _, _, _, tech, job, _, _ = await scanned_job(api_db, admin)
    world.act_as(technician(tech))
    c = world.client
    photo = (await upload(world, job, "before", jpeg(b"door"))).json()

    back = await c.post(f"/jobs/{job}/return", json={"reason": "  The owner was not there  "})
    assert back.status_code == 200, back.text
    assert (back.json()["status"], back.json()["return_reason"]) == ("returned", "The owner was not there")
    assert back.json()["returned_at"]
    assert list(stored(world)) == [f"install/{job}/before-{photo['sha256']}.jpg"], "the office still sees it"
    assert (await c.post(f"/jobs/{job}/return", json={"reason": "again"})).json() == back.json()
    world.act_as(technician(tech, step_up=True))
    refused(await c.post(f"/jobs/{job}/activate"), 409, "job_state")


async def test_the_reason_is_one_to_two_hundred_characters_of_text(world: World, api_db, admin):
    _, _, _, tech, job, _, _ = await assigned_job(api_db, admin)
    world.act_as(technician(tech))
    c = world.client
    invalid(await c.post(f"/jobs/{job}/return", json={}), "body.reason", "missing")
    invalid(await c.post(f"/jobs/{job}/return", json={"reason": ""}), "body.reason", "string_too_short")
    invalid(await c.post(f"/jobs/{job}/return", json={"reason": "x" * 201}), "body.reason", "string_too_long")
    invalid(
        await c.post(f"/jobs/{job}/return", json={"reason": "late", "status": "live"}), "body.status", "extra_forbidden"
    )
    invalid(await c.post(f"/jobs/{job}/return", json={"reason": "   "}), "body.reason", "string_too_short")
    assert (await c.post(f"/jobs/{job}/return", json={"reason": "x" * 200})).json()["status"] == "returned"


async def test_another_technicians_job_is_the_same_404_and_only_technicians_return_from_jobs(
    world: World, api_db, admin
):
    _, owner, tenant, _, job, _, _ = await assigned_job(api_db, admin)
    other = await api_db.call_value(
        "identity.user_create", BOOTSTRAP, "technician", f"+2547{digits(8)}", None, "Fundi Two", "contractor"
    )
    world.act_as(technician(other))

    def body(r) -> dict:
        refused(r, 404, "job_not_found")
        return {k: v for k, v in r.json()["error"].items() if k != "request_id"}

    reason = {"reason": "not mine"}
    unknown = uuid4()
    assert body(await world.client.post(f"/jobs/{job}/return", json=reason)) == body(
        await world.client.post(f"/jobs/{unknown}/return", json=reason)
    )
    for actor in (staff(BOOTSTRAP, "super", step_up=True), member(owner, tenant, "owner")):
        world.act_as(actor)
        refused(await world.client.post(f"/jobs/{job}/return", json=reason), 403, "permission_denied")


async def test_the_office_returns_any_technicians_job_only_with_technicians_edit(world: World, api_db, admin):
    _, owner, tenant, _, job, _, _ = await scanned_job(api_db, admin)
    url = f"/staff/jobs/{job}/return"
    reason = {"reason": "The vehicle was sold"}
    for actor in (staff(BOOTSTRAP, "support"), member(owner, tenant, "owner")):
        world.act_as(actor)
        refused(await world.client.post(url, json=reason), 403, "permission_denied")

    world.act_as(staff(BOOTSTRAP, "ops"))
    back = await world.client.post(url, json=reason)
    assert back.status_code == 200, back.text
    assert (back.json()["status"], back.json()["return_reason"]) == ("returned", "The vehicle was sold")
    refused(await world.client.post(f"/staff/jobs/{uuid4()}/return", json=reason), 404, "job_not_found")
