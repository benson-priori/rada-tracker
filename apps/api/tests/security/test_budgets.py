"""Per-principal daily action budgets. Enforces ADR-0018 section 6 and threat-model delta 18."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from rada.api.routers import live
from rada.api.security.budgets import next_operating_day_start, operating_day
from rada.api.security.deps import daily_pool
from rada.api.services import services
from tests.security.conftest import TECH_EMAIL, bearer, make_settings, otp_login


async def test_budget_blocks_at_limit_and_warns_once_at_80_percent(world, client, monkeypatch):
    world.settings.api_daily_budget_technician = 10
    world.app.state.security.budgets.limits["technician"] = 10
    tokens = await otp_login(client, world, email=TECH_EMAIL)
    codes = []
    for _ in range(11):
        codes.append((await client.get("/jobs", headers=bearer(tokens))).status_code)
    assert codes[:10] == [200] * 10 and codes[10] == 429
    r = await client.get("/jobs", headers=bearer(tokens))
    assert r.status_code == 429 and r.json()["error"]["code"] == "budget_exhausted"
    assert int(r.headers["retry-after"]) > 0
    warnings = [a for a in world.store.alerts if a["rule"] == "budget_warning"]
    assert len(warnings) == 1 and warnings[0]["payload"]["count"] == 8


async def test_budget_resets_at_the_next_operating_day(world, client):
    world.app.state.security.budgets.limits["technician"] = 2
    tokens = await otp_login(client, world, email=TECH_EMAIL, trusted=True)
    assert (await client.get("/jobs", headers=bearer(tokens))).status_code == 200
    assert (await client.get("/jobs", headers=bearer(tokens))).status_code == 200
    assert (await client.get("/jobs", headers=bearer(tokens))).status_code == 429
    world.clock.current = next_operating_day_start(world.clock.now())
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200
    assert (await client.get("/jobs", headers=bearer(r.json()))).status_code == 200


def test_operating_day_boundary_is_0300_nairobi():
    assert operating_day(datetime(2026, 10, 15, 23, 30, tzinfo=UTC)) == "2026-10-15"
    assert operating_day(datetime(2026, 10, 16, 0, 30, tzinfo=UTC)) == "2026-10-16"
    assert next_operating_day_start(datetime(2026, 10, 16, 0, 30, tzinfo=UTC)) == datetime(
        2026, 10, 17, 0, 0, tzinfo=UTC
    )


def test_budget_defaults_per_kind():
    s = make_settings()
    assert (
        s.api_daily_budget_owner_user,
        s.api_daily_budget_technician,
        s.api_daily_budget_staff,
        s.api_daily_budget_support_grant,
        s.api_daily_budget_live_reads,
    ) == (2000, 1000, 5000, 500, 10000)


def live_map(world) -> None:
    async def none(*_):
        return []

    world.app.include_router(live.router)
    fake = SimpleNamespace(fleet=SimpleNamespace(vehicle_statuses=none, latest_positions=none))
    world.app.dependency_overrides[services] = lambda: fake


async def test_a_map_left_open_never_uses_up_the_owners_own_allowance(world, client):
    live_map(world)
    world.app.state.security.budgets.limits["owner_user"] = 3
    world.app.state.security.budgets.pool_limits["live"] = 5
    headers = bearer(await otp_login(client, world), world.t1)
    polls = [(await client.get("/live/status", headers=headers)).status_code for _ in range(6)]
    assert polls == [200] * 5 + [429]
    r = await client.get("/live/positions", headers=headers)
    assert r.status_code == 429 and r.json()["error"]["code"] == "budget_exhausted"
    screens = [(await client.get(f"/vehicles/{world.v1}", headers=headers)).status_code for _ in range(4)]
    assert screens == [200] * 3 + [429], "the owner's own allowance is untouched by the map and still capped"


async def test_the_live_pool_is_per_user_and_warns_with_its_name(world, client):
    live_map(world)
    world.app.state.security.budgets.pool_limits["live"] = 5
    owner = bearer(await otp_login(client, world), world.t1)
    for _ in range(5):
        assert (await client.get("/live/status", headers=owner)).status_code == 200
    assert (await client.get("/live/status", headers=owner)).status_code == 429
    warnings = [a for a in world.store.alerts if a["rule"] == "budget_warning"]
    assert [(w["subject"], w["payload"]["pool"], w["payload"]["count"]) for w in warnings] == [
        (str(world.owner), "live", 4)
    ]


def test_an_unknown_pool_fails_at_import_not_on_a_request():
    with pytest.raises(ValueError, match="unknown budget pool"):
        daily_pool("everything")
