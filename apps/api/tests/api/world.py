"""What the route tests share: the app over the throwaway database with fake SMS gateways, seeded actors in place of
a bearer token, and the checks on the error envelope."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI

from rada.adapters.email import FakeEmailGateway
from rada.api.security.deps import current_actor
from rada.identity.actor import Actor, Membership
from rada.identity.testing import FakeSms
from rada.identity.users import IdentityUsers
from rada.tenancy.store import TenancyStore

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")
APP = "https://app.rada.example"


def new_phone() -> str:
    return f"+2547{uuid4().int % 10**8:08d}"


def new_email() -> str:
    return f"staff-{uuid4().hex[:12]}@rada.example"


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    otp: FakeSms
    notice: FakeSms
    email: FakeEmailGateway
    users: IdentityUsers
    tenancy: TenancyStore

    def act_as(self, actor: Actor | None) -> None:
        if actor is None:
            self.app.dependency_overrides.pop(current_actor, None)
        else:
            self.app.dependency_overrides[current_actor] = lambda: actor


def stepped() -> datetime:
    return datetime.now(UTC) + timedelta(minutes=5)


def staff(user: UUID, role: str, *, step_up: bool = False) -> Actor:
    return Actor(
        user_id=user, kind="staff", session_id=uuid4(), role=role, stepped_up_until=stepped() if step_up else None
    )


def member(user: UUID, tenant: UUID, role: str, *, step_up: bool = True) -> Actor:
    return Actor(
        user_id=user,
        kind="owner_user",
        session_id=uuid4(),
        tenant_id=tenant,
        role=role,
        memberships=(Membership(tenant, role),),
        stepped_up_until=stepped() if step_up else None,
    )


async def staff_user(world: World, role: str) -> UUID:
    return await world.users.user_create(BOOTSTRAP, "staff", None, new_email(), f"Staff {role}", role)


async def fleet(world: World) -> tuple[UUID, UUID]:
    owner = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), new_email(), "Fleet Owner", None)
    return owner, (await world.tenancy.tenant_create(BOOTSTRAP, "owner", "Fleet One", owner)).id


def code_in(sms: FakeSms) -> str:
    return re.search(r"\b(\d{6})\b", sms.sent[-1]["body"]).group(1)


def email_code_in(email: FakeEmailGateway) -> str:
    return re.search(r"\b(\d{6})\b", email.sent[-1].body_text).group(1)


def refused(r: httpx.Response, status: int, code: str) -> None:
    assert r.status_code == status, r.text
    assert r.json()["error"]["code"] == code, r.text


async def sign_in(world: World, email: str, **body) -> dict[str, str]:
    r = await world.client.post("/auth/otp/send", json={"email": email})
    assert r.status_code == 202, r.text
    r = await world.client.post("/auth/otp/verify", json={"email": email, "code": email_code_in(world.email), **body})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def invalid(r: httpx.Response, path: str, kind: str) -> None:
    refused(r, 400, "invalid")
    assert {"path": path, "type": kind} in r.json()["error"]["fields"], r.text
