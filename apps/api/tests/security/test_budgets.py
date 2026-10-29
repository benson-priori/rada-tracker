"""Per-principal daily action budgets. Enforces ADR-0018 section 6 and threat-model delta 18."""

from datetime import UTC, datetime

from rada.api.security.budgets import next_operating_day_start, operating_day
from tests.security.conftest import TECH_PHONE, bearer, make_settings, otp_login


async def test_budget_blocks_at_limit_and_warns_once_at_80_percent(world, client, monkeypatch):
    world.settings.api_daily_budget_technician = 10
    world.app.state.security.budgets.limits["technician"] = 10
    tokens = await otp_login(client, world, phone=TECH_PHONE)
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
    tokens = await otp_login(client, world, phone=TECH_PHONE, trusted=True)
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
    ) == (2000, 1000, 5000, 500)
