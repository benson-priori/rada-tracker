"""Function-level authorization matrix and path or method tricks. Enforces REVIEW R3.1, R3.5, R9.2."""

import pytest

from tests.security.conftest import (
    MANAGER_EMAIL,
    MEMBER_EMAIL,
    OWNER_EMAIL,
    TECH_EMAIL,
    bearer,
    otp_login,
    staff_login,
)

STAFF_ROUTES = [("GET", "/office/devices"), ("POST", "/office/devices/354002395635202/stock")]
TRICKS = [
    "/office/devices",
    "/Office/devices",
    "/office/devices/",
    "/office//devices",
    "/office/./devices",
    "/office/%64evices",
    "/office/devices.json",
    "/office/devices?admin=true",
    "/office/devices;x",
]


@pytest.mark.parametrize("email", [OWNER_EMAIL, MANAGER_EMAIL, MEMBER_EMAIL, TECH_EMAIL])
@pytest.mark.parametrize("method,path", STAFF_ROUTES)
async def test_non_staff_tokens_cannot_reach_staff_routes(client, world, email, method, path):
    tokens = await otp_login(client, world, email=email)
    r = await client.request(method, path, headers=bearer(tokens))
    assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied"


@pytest.mark.parametrize("path", TRICKS)
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
async def test_path_and_method_tricks_never_open_a_staff_route(client, world, path, method):
    tokens = await otp_login(client, world, email=TECH_EMAIL)
    r = await client.request(
        method, path, headers={**bearer(tokens), "X-HTTP-Method-Override": "GET", "X-Original-Method": "GET"}
    )
    assert r.status_code in (403, 404, 405), (method, path, r.status_code)
    if r.status_code != 405 and method != "HEAD":
        assert r.json()["error"]["code"] in ("permission_denied", "not_found", "method_not_allowed")


async def test_staff_matrix_on_sample_routes(client, world):
    staff = await staff_login(client, world)
    assert (await client.get("/office/devices", headers=bearer(staff))).status_code == 200
    assert (await client.post("/office/devices/354002395635202/stock", headers=bearer(staff))).status_code == 200
    world.store.users[world.staff].set_role("support")
    r = await client.post("/office/devices/354002395635202/stock", headers=bearer(staff))
    assert r.status_code == 403
    assert (await client.get("/office/devices", headers=bearer(staff))).status_code == 200
    r = await client.get("/jobs", headers=bearer(staff))
    assert r.status_code == 403


async def test_technician_reaches_only_technician_routes(client, world):
    tokens = await otp_login(client, world, email=TECH_EMAIL)
    assert (await client.get("/jobs", headers=bearer(tokens))).status_code == 200
    r = await client.get(f"/vehicles/{world.v1}", headers=bearer(tokens))
    assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied"
    r = await client.get("/me", headers={**bearer(tokens), "X-Rada-Tenant": str(world.t1)})
    assert r.status_code == 403 and r.json()["error"]["code"] == "tenant_forbidden"


async def test_requires_rejects_unknown_permission_names_at_definition_time():
    from rada.api.security.deps import requires

    with pytest.raises(ValueError):
        requires("fleet_vew")
