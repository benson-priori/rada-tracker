"""A technician's `/jobs` routes over the database: a visit from the list through the scan, the identify and every
check, the server judging each window kind on the database's clock; another technician's job answers exactly like
one that does not exist; staff and fleet members are refused before any procedure runs. The office's `/staff/jobs`
lists every technician's jobs for staff who view technicians, and refuses everyone else."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from rada.devices.pg_store import PgDeviceStore
from rada.identity.actor import Actor
from tests.api.world import BOOTSTRAP, World, invalid, member, refused, staff, stepped
from tests.fleet.test_fleet_pg import ALPHA, digits
from tests.install.test_install_pg import assigned_job, report

WINDOWS = ("power", "ignition", "gps", "sim")


def technician(user: UUID, *, step_up: bool = False) -> Actor:
    return Actor(
        user_id=user,
        kind="technician",
        session_id=uuid4(),
        role="contractor",
        stepped_up_until=stepped() if step_up else None,
    )


async def test_a_technician_runs_a_visit_through_the_job_routes(world: World, api_db, listener_db, admin):
    _, owner, tenant, tech, job, imei, plate = await assigned_job(api_db, admin)
    world.act_as(technician(tech))
    c = world.client

    listed = (await c.get("/jobs", params={"status": "scheduled"})).json()["items"]
    mine = next(j for j in listed if j["id"] == str(job))
    assert (mine["plate"], mine["imei"]) == (plate.upper(), None)
    assert not {"tenant_id", "technician_id", "request_id", "vehicle_id"} & mine.keys()

    invalid(await c.post(f"/jobs/{job}/scan", json={"imei": "12345"}), "body.imei", "string_pattern_mismatch")
    scanned = await c.post(f"/jobs/{job}/scan", json={"imei": imei})
    assert scanned.status_code == 200, scanned.text
    assert (scanned.json()["imei"], scanned.json()["status"]) == (imei, "checks_running")

    refused(await c.post(f"/jobs/{job}/checks/power", json={}), 409, "check_not_begun")
    windows = {}
    for kind in WINDOWS:
        r = await c.post(f"/jobs/{job}/checks/{kind}/begin", json={})
        assert r.status_code == 200, r.text
        windows[kind] = r.json()
    assert datetime.fromisoformat(windows["gps"]["ends_at"]) - datetime.fromisoformat(
        windows["gps"]["started_at"]
    ) == timedelta(minutes=5)
    again = (await c.post(f"/jobs/{job}/checks/gps/begin", json={"restart": False})).json()
    assert again["started_at"] == windows["gps"]["started_at"]

    early = (await c.post(f"/jobs/{job}/checks/power", json={})).json()
    assert (early["result"], early["recorded"]) == ("pending", False)

    now = datetime.now(UTC)
    cycle = [report(now - timedelta(seconds=s), ignition) for s, ignition in ((3, 0), (2, 1), (1, 0))]
    await PgDeviceStore(listener_db).ingest_batch(imei, "test", b"", cycle)
    await listener_db.call_value("devices.attest_sim", imei, "89254021" + digits(11))

    unit = (await c.get(f"/jobs/{job}/device-status")).json()
    assert (unit["imei"], unit["voltage_mv"]) == (imei, 27900)
    fixes = (await c.get(f"/jobs/{job}/positions")).json()["items"]
    assert [f["ignition"] for f in fixes] == [0, 1, 0]

    phone = {"lat": ALPHA[0], "lon": ALPHA[1], "accuracy_m": 10}
    for kind in WINDOWS:
        body = {"phone": phone} if kind == "gps" else {}
        run = (await c.post(f"/jobs/{job}/checks/{kind}", json=body)).json()
        assert (run["kind"], run["result"], run["recorded"]) == (kind, "pass", True), run
        assert run["started_at"] == windows[kind]["started_at"]
    tamper = (await c.post(f"/jobs/{job}/checks/tamper", json={"result": "pass"})).json()
    assert (tamper["reason"], tamper["recorded"], tamper["started_at"]) == ("by_hand", True, None)

    refused(await c.post(f"/jobs/{job}/checks/power", json={"result": "pass"}), 400, "check_input_invalid")
    refused(await c.post(f"/jobs/{job}/checks/mounting", json={}), 400, "check_input_invalid")
    refused(await c.post(f"/jobs/{job}/checks/sim", json={"phone": phone}), 400, "check_input_invalid")
    invalid(
        await c.post(f"/jobs/{job}/checks/gps", json={"phone": {**phone, "lat": 91}}),
        "body.phone.lat",
        "less_than_equal",
    )
    refused(await c.post(f"/jobs/{job}/checks/radio", json={}), 400, "invalid")
    refused(await c.post(f"/jobs/{job}/checks/power", json={"recorded_at": now.isoformat()}), 400, "invalid")

    stored = (await c.get(f"/jobs/{job}/checks")).json()["items"]
    assert {s["kind"] for s in stored} == {*WINDOWS, "tamper"} and all(s["result"] == "pass" for s in stored)

    asked = await c.post(f"/jobs/{job}/identify")
    assert asked.status_code == 202, asked.text
    command = asked.json()["command_id"]
    assert (await c.post(f"/jobs/{job}/identify")).json()["command_id"] == command
    reply = await c.get(f"/jobs/{job}/identify/{command}")
    assert reply.status_code == 200 and reply.json()["status"] == "queued", reply.text
    refused(await c.get(f"/jobs/{job}/identify/{command + 1000000}"), 404, "command_not_found")


async def test_another_technicians_job_is_the_same_404_as_one_that_does_not_exist(world: World, api_db, admin):
    _, owner, tenant, tech, job, imei, _ = await assigned_job(api_db, admin)
    other = await api_db.call_value(
        "identity.user_create", BOOTSTRAP, "technician", f"+2547{digits(8)}", None, "Fundi Two", "contractor"
    )
    world.act_as(technician(other))

    def body(r) -> dict:
        refused(r, 404, "job_not_found")
        return {k: v for k, v in r.json()["error"].items() if k != "request_id"}

    for path in ("", "/checks", "/device-status", "/positions"):
        assert body(await world.client.get(f"/jobs/{job}{path}")) == body(
            await world.client.get(f"/jobs/{uuid4()}{path}")
        ), path
    assert body(await world.client.post(f"/jobs/{job}/scan", json={"imei": imei})) == body(
        await world.client.post(f"/jobs/{uuid4()}/scan", json={"imei": imei})
    )
    assert job not in {UUID(j["id"]) for j in (await world.client.get("/jobs")).json()["items"]}

    world.act_as(technician(tech))
    assert (await world.client.get(f"/jobs/{job}")).status_code == 200

    for actor in (staff(BOOTSTRAP, "super", step_up=True), member(owner, tenant, "owner")):
        world.act_as(actor)
        refused(await world.client.get("/jobs"), 403, "permission_denied")
        refused(await world.client.get(f"/jobs/{job}"), 403, "permission_denied")
        refused(await world.client.post(f"/jobs/{job}/scan", json={"imei": imei}), 403, "permission_denied")


async def test_the_office_lists_every_technicians_jobs_and_only_staff_who_view_technicians_may(
    world: World, api_db, admin
):
    _, owner, tenant, tech, job, _, plate = await assigned_job(api_db, admin)
    world.act_as(staff(BOOTSTRAP, "ops"))
    c = world.client

    listed = (await c.get("/staff/jobs", params={"status": "scheduled", "limit": 500})).json()["items"]
    found = next(j for j in listed if j["id"] == str(job))
    assert found["plate"] == plate.upper()
    narrowed = (await c.get("/staff/jobs", params={"technician_id": str(tech)})).json()["items"]
    assert [j["id"] for j in narrowed] == [str(job)]
    found = (await c.get("/staff/jobs", params={"q": plate.replace(" ", ""), "limit": 1})).json()
    assert ([j["id"] for j in found["items"]], found["total"]) == ([str(job)], 1)
    later = (await c.get("/staff/jobs", params={"technician_id": str(tech), "offset": 1})).json()
    assert (later["items"], later["total"]) == ([], 1)
    invalid(await c.get("/staff/jobs", params={"limit": 501}), "query.limit", "less_than_equal")
    invalid(await c.get("/staff/jobs", params={"q": "a\x00"}), "query.q", "string_pattern_mismatch")
    assert (await c.get("/staff/jobs", params={"q": "%"})).json()["total"] == 0

    for actor in (staff(BOOTSTRAP, "finance"), technician(tech), member(owner, tenant, "owner")):
        world.act_as(actor)
        refused(await world.client.get("/staff/jobs"), 403, "permission_denied")
