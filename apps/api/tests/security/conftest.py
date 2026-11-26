import base64
import re
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import APIRouter, Depends, FastAPI
from pydantic import SecretStr

from rada.adapters.email import FakeEmailGateway
from rada.adapters.sms.wording import SeedWordings
from rada.adapters.totp import port as totp
from rada.api.security.app import install_security
from rada.api.security.deps import (
    current_actor,
    object_or_404,
    rate_limited,
    requires,
    requires_no_cooling,
    requires_step_up,
    tenant_scope,
)
from rada.api.security.models import Name, Plate, ResponseModel, StrictModel
from rada.core.settings import Settings
from rada.identity import passwords
from rada.identity.actor import Actor
from rada.identity.memory_store import MemoryIdentityStore
from rada.identity.secretbox import SecretBox
from rada.identity.service import Identity
from rada.identity.testing import FakeBreachChecker, FakeClock, FakeSms

OWNER_PHONE = "+254712345678"
MANAGER_PHONE = "+254722000111"
MEMBER_PHONE = "+254733000222"
OTHER_OWNER_PHONE = "+254700111222"
TECH_PHONE = "+254701774310"
OWNER_EMAIL = "owner@rada.example"
MANAGER_EMAIL = "manager@rada.example"
MEMBER_EMAIL = "member@rada.example"
OTHER_OWNER_EMAIL = "other@rada.example"
TECH_EMAIL = "tech@rada.example"
STAFF_EMAIL = "mercy@rada.example"
STAFF_PASSWORD = "a long staff passphrase 2026"
TOTP_KEY = base64.urlsafe_b64encode(bytes(range(32))).decode()


def make_settings(**overrides) -> Settings:
    base = {
        "otp_pepper": SecretStr("pepper-for-tests-only-0123456789"),
        "totp_key": SecretStr(TOTP_KEY),
        "_env_file": None,
    }
    base.update(overrides)
    return Settings(**base)


class ProfileIn(StrictModel):
    name: Name


class VehicleOut(ResponseModel):
    vehicle_id: UUID
    plate: Plate


class PaymentTargetIn(StrictModel):
    till: str


def sample_routes(vehicles: dict[tuple[UUID, UUID], str]) -> APIRouter:
    r = APIRouter(dependencies=[Depends(rate_limited("api"))])

    async def find(tenant: UUID, vehicle_id: UUID):
        plate = vehicles.get((tenant, vehicle_id))
        return None if plate is None else {"vehicle_id": vehicle_id, "plate": plate}

    @r.get("/vehicles/{vehicle_id}", response_model=VehicleOut, dependencies=[Depends(requires("fleet_view"))])
    async def get_vehicle(
        vehicle_id: UUID, actor: Actor = Depends(current_actor), tenant: UUID = Depends(tenant_scope)
    ):
        row = await object_or_404(find(tenant, vehicle_id))
        if not actor.scoped_to(row["plate"]):
            await object_or_404(find(tenant, uuid4()))
        return VehicleOut(**row)

    @r.post(
        "/vehicles/{vehicle_id}/payment-target",
        status_code=204,
        dependencies=[
            Depends(requires("payment_target_edit")),
            Depends(requires_step_up),
            Depends(requires_no_cooling),
        ],
    )
    async def set_target(vehicle_id: UUID, body: PaymentTargetIn, tenant: UUID = Depends(tenant_scope)):
        await object_or_404(find(tenant, vehicle_id))

    @r.patch("/profile", status_code=204)
    async def profile(body: ProfileIn, actor: Actor = Depends(current_actor)):
        return None

    @r.get("/office/devices", dependencies=[Depends(requires("inventory_view"))])
    async def office_devices(actor: Actor = Depends(current_actor)):
        return {"kind": actor.kind}

    @r.post("/office/devices/{imei}/stock", dependencies=[Depends(requires("inventory_edit"))])
    async def office_stock(imei: str, actor: Actor = Depends(current_actor)):
        return {"ok": True}

    @r.get("/jobs", dependencies=[Depends(requires("jobs_mine"))])
    async def jobs(actor: Actor = Depends(current_actor)):
        return {"items": []}

    return r


@pytest.fixture
def world():
    clock, sms, email, breach = FakeClock(), FakeSms(), FakeEmailGateway(), FakeBreachChecker()
    store = MemoryIdentityStore(clock)
    settings = make_settings()
    identity = Identity(store, sms, settings, email=email, clock=clock, breach_checker=breach, wordings=SeedWordings())
    t1, t2 = uuid4(), uuid4()
    v1, v2 = uuid4(), uuid4()
    vehicles = {(t1, v1): "KDK 412B", (t2, v2): "KDN 630C"}
    owner = store.seed_user("owner_user", phone=OWNER_PHONE, email=OWNER_EMAIL, memberships=[(t1, "owner", None)])
    manager = store.seed_user(
        "owner_user", phone=MANAGER_PHONE, email=MANAGER_EMAIL, memberships=[(t1, "manager", None)]
    )
    member = store.seed_user(
        "owner_user",
        phone=MEMBER_PHONE,
        email=MEMBER_EMAIL,
        memberships=[(t1, "member", frozenset({"KDR 215J"}))],
    )
    other = store.seed_user(
        "owner_user", phone=OTHER_OWNER_PHONE, email=OTHER_OWNER_EMAIL, memberships=[(t2, "owner", None)]
    )
    tech = store.seed_user("technician", phone=TECH_PHONE, email=TECH_EMAIL, role="in_house")
    secret = totp.generate_secret()
    staff_id = uuid4()
    staff = store.seed_user(
        "staff",
        email=STAFF_EMAIL,
        role="ops",
        user_id=staff_id,
        password_hash=passwords.hash_password(STAFF_PASSWORD),
        totp_secret_enc=SecretBox.from_setting(TOTP_KEY).encrypt(secret, staff_id.bytes),
    )
    app = FastAPI()
    install_security(app, settings=settings, identity=identity)
    app.include_router(sample_routes(vehicles))
    return SimpleNamespace(
        clock=clock,
        sms=sms,
        email=email,
        store=store,
        settings=settings,
        identity=identity,
        app=app,
        t1=t1,
        t2=t2,
        v1=v1,
        v2=v2,
        owner=owner,
        manager=manager,
        member=member,
        other=other,
        tech=tech,
        staff=staff,
        staff_secret=secret,
    )


@pytest.fixture
async def client(world):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=world.app, raise_app_exceptions=False), base_url="http://test"
    ) as c:
        yield c


def email_code(world) -> str:
    m = re.search(r"\b(\d{6})\b", world.email.sent[-1].body_text)
    assert m is not None
    return m.group(1)


async def otp_login(http, world, email=OWNER_EMAIL, ip="41.90.1.2", client="web", **body):
    r = await http.post("/auth/otp/send", json={"email": email}, headers={"X-Real-IP": ip})
    assert r.status_code == 202, r.text
    code = email_code(world)
    r = await http.post(
        "/auth/otp/verify", json={"email": email, "code": code, "client": client, **body}, headers={"X-Real-IP": ip}
    )
    assert r.status_code == 200, r.text
    return r.json()


async def staff_login(client, world, ip="41.90.1.2"):
    r = await client.post(
        "/auth/staff/login", json={"email": STAFF_EMAIL, "password": STAFF_PASSWORD}, headers={"X-Real-IP": ip}
    )
    assert r.status_code == 200, r.text
    code = email_code(world)
    r = await client.post(
        "/auth/staff/totp", json={"login_token": r.json()["login_token"], "code": code}, headers={"X-Real-IP": ip}
    )
    assert r.status_code == 200, r.text
    return r.json()


def bearer(tokens: dict, tenant: UUID | None = None) -> dict:
    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    if tenant is not None:
        h["X-Rada-Tenant"] = str(tenant)
    return h
