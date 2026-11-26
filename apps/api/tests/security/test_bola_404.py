"""Object-level authorization: cross-tenant ids are indistinguishable from missing ones. Enforces REVIEW R3.2,
R3.3, R3.4 and threat-model delta 9."""

from uuid import uuid4

import pytest

from tests.security.conftest import MEMBER_EMAIL, OTHER_OWNER_EMAIL, bearer, email_code, otp_login


async def test_own_vehicle_is_visible(client, world):
    tokens = await otp_login(client, world)
    r = await client.get(f"/vehicles/{world.v1}", headers=bearer(tokens))
    assert r.status_code == 200 and r.json() == {"vehicle_id": str(world.v1), "plate": "KDK 412B"}


@pytest.mark.parametrize(
    "method,path_suffix,body",
    [
        ("GET", "", None),
        ("POST", "/payment-target", {"till": "123456"}),
    ],
)
async def test_cross_tenant_id_is_404_like_a_missing_one(client, world, method, path_suffix, body):
    tokens = await otp_login(client, world)
    if method == "POST":
        await client.post("/auth/step-up/send", headers=bearer(tokens))
        code = email_code(world)
        await client.post("/auth/step-up", json={"method": "email_code", "code": code}, headers=bearer(tokens))
    cross = await client.request(method, f"/vehicles/{world.v2}{path_suffix}", json=body, headers=bearer(tokens))
    missing = await client.request(method, f"/vehicles/{uuid4()}{path_suffix}", json=body, headers=bearer(tokens))
    assert cross.status_code == missing.status_code == 404
    assert cross.json()["error"]["code"] == missing.json()["error"]["code"] == "not_found"
    assert set(cross.json()["error"]) == set(missing.json()["error"])


async def test_tenant_header_must_match_membership(client, world):
    tokens = await otp_login(client, world)
    r = await client.get(f"/vehicles/{world.v2}", headers=bearer(tokens, world.t2))
    assert r.status_code == 403 and r.json()["error"]["code"] == "tenant_forbidden"
    other = await otp_login(client, world, email=OTHER_OWNER_EMAIL)
    r = await client.get(f"/vehicles/{world.v1}", headers=bearer(other, world.t1))
    assert r.status_code == 403
    r = await client.get(f"/vehicles/{world.v1}", headers=bearer(other))
    assert r.status_code == 404
    r = await client.get(f"/vehicles/{world.v1}", headers={**bearer(tokens), "X-Rada-Tenant": "not-a-uuid"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "tenant_header_invalid"


async def test_member_scope_hides_other_plates_as_404(client, world):
    tokens = await otp_login(client, world, email=MEMBER_EMAIL)
    r = await client.get(f"/vehicles/{world.v1}", headers=bearer(tokens))
    assert r.status_code == 404


async def test_non_uuid_ids_are_400_not_500(client, world):
    tokens = await otp_login(client, world)
    r = await client.get("/vehicles/1", headers=bearer(tokens))
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid"
    r = await client.get("/vehicles/' OR 1=1--", headers=bearer(tokens))
    assert r.status_code == 400
