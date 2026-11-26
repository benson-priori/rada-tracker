"""The phone change over the real procedures (235, 240) through `create_app`: what the memory double cannot prove."""

from uuid import uuid4

import httpx
import pytest

from rada.adapters.email import FakeEmailGateway
from rada.api.app import create_app
from rada.identity.testing import FakeSms
from rada.identity.users import IdentityUsers
from rada.tenancy.store import TenancyStore
from tests.api.world import APP, BOOTSTRAP, World, code_in, fleet, member, new_phone, refused
from tests.identity.conftest import settings_for_tests


@pytest.fixture
async def pg(api_db):
    otp, notice, email = FakeSms(), FakeSms(), FakeEmailGateway()
    settings = settings_for_tests().model_copy(update={"web_app_url": APP})
    app = create_app(settings, api_db, otp_sms=otp, notice_sms=notice, email_sender=email)
    transport = httpx.ASGITransport(app=app, client=(f"10.8.{uuid4().int % 250}.{uuid4().int % 250}", 40000))
    async with httpx.AsyncClient(transport=transport, base_url="http://rada.test") as client:
        yield World(app, client, otp, notice, email, IdentityUsers(api_db), TenancyStore(api_db))


async def signed_in_owner(pg: World) -> str:
    owner, tenant = await fleet(pg)
    pg.act_as(member(owner, tenant, "owner"))
    return (await pg.client.get("/me/profile")).json()["phone"]


def wrong(code: str) -> str:
    return "111111" if code == "000000" else "000000"


async def begin(pg: World, phone: str) -> str:
    r = await pg.client.post("/me/phone", json={"phone": phone})
    assert r.status_code == 202, r.text
    return code_in(pg.otp)


async def test_a_change_moves_the_phone_and_starts_cooling(pg):
    await signed_in_owner(pg)
    target = new_phone()
    code = await begin(pg, target)
    assert pg.otp.sent[-1]["to"] == target
    r = await pg.client.post("/me/phone/verify", json={"code": code})
    assert r.status_code == 200, r.text
    assert r.json()["phone"] == target and r.json()["cooling_until"] is not None


async def test_after_a_completed_change_any_further_code_is_refused_and_nothing_moves(pg):
    await signed_in_owner(pg)
    target = new_phone()
    code = await begin(pg, target)
    assert (await pg.client.post("/me/phone/verify", json={"code": code})).status_code == 200
    refused(await pg.client.post("/me/phone/verify", json={"code": wrong(code)}), 400, "invalid_code")
    assert (await pg.client.get("/me/profile")).json()["phone"] == target


async def test_a_number_taken_meanwhile_is_told_only_to_the_holder_of_the_code(pg):
    before = await signed_in_owner(pg)
    target = new_phone()
    code = await begin(pg, target)
    await pg.users.user_create(BOOTSTRAP, "owner_user", target, None, "Someone Else", None)
    refused(await pg.client.post("/me/phone/verify", json={"code": wrong(code)}), 400, "invalid_code")
    refused(await pg.client.post("/me/phone/verify", json={"code": code}), 409, "phone_in_use")
    profile = (await pg.client.get("/me/profile")).json()
    assert profile["phone"] == before and profile["cooling_until"] is None


async def test_a_taken_number_answers_alike_and_sends_nothing(pg):
    await signed_in_owner(pg)
    taken = new_phone()
    await pg.users.user_create(BOOTSTRAP, "owner_user", taken, None, "Someone Else", None)
    sent = len(pg.otp.sent)
    r = await pg.client.post("/me/phone", json={"phone": taken})
    assert r.status_code == 202 and r.json() == {"status": "sent_if_available"}
    assert len(pg.otp.sent) == sent
