"""Rate classes, escalation, bounded store, trusted-proxy ip. Enforces REVIEW R4.1, R4.2, ADR-0018 and
threat-model delta 3."""

import re

import httpx
import pytest
from fastapi import FastAPI

from rada.adapters.sms.wording import SeedWordings
from rada.api.security.app import install_security
from rada.api.security.ratelimit import CLASSES, FAIL_CLOSED, Decision, Escalator, MemoryRateLimitStore, RateLimiter
from rada.identity.memory_store import OTP_EMAIL_PER_HOUR, OTP_IP_PER_HOUR
from rada.identity.testing import FakeClock
from tests.contract import DB_DIR
from tests.security.conftest import OTHER_OWNER_EMAIL, OWNER_EMAIL, bearer, make_settings, otp_login


async def test_otp_send_limited_per_email_not_only_per_ip(client, world):
    for i in range(10):
        r = await client.post("/auth/otp/send", json={"email": OWNER_EMAIL}, headers={"X-Real-IP": f"10.0.1.{i}"})
        assert r.status_code == 202
        world.clock.advance(seconds=61)
    r = await client.post("/auth/otp/send", json={"email": OWNER_EMAIL}, headers={"X-Real-IP": "10.0.0.9"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert int(r.headers["retry-after"]) > 0
    assert "x-ratelimit-limit" not in r.headers
    r = await client.post("/auth/otp/send", json={"email": OTHER_OWNER_EMAIL}, headers={"X-Real-IP": "10.0.0.9"})
    assert r.status_code == 202


def test_the_code_limits_are_the_same_in_the_api_the_database_and_the_memory_store():
    """Were the database the stricter one, the API would answer 202 for a code it never sent."""
    api = {rule.name: (rule.window_seconds, rule.limit) for rule in CLASSES["otp_send"]}
    sql = (DB_DIR / "procs" / "identity" / "072_email_otp_issue.sql").read_text(encoding="utf-8")
    database = {
        dimension: tuple(map(int, re.search(pattern, sql).groups()))
        for dimension, pattern in {
            "email": r"rate_limit_hit\(v_email_key, (\d+), (\d+)\)",
            "ip": r"rate_limit_hit\('otp_send:ip:'[^,]*, '-'\), (\d+), (\d+)\)",
        }.items()
    }
    assert database == {"email": api["otp_send_email"], "ip": api["otp_send_ip"]}
    assert api["otp_send_email"] == (3600, OTP_EMAIL_PER_HOUR) and api["otp_send_ip"] == (3600, OTP_IP_PER_HOUR)


async def test_a_code_is_resent_only_after_60_seconds_for_any_email_and_a_refusal_costs_no_budget(client, world):
    for email in (OWNER_EMAIL, "unknown@rada.example"):
        first = await client.post("/auth/otp/send", json={"email": email}, headers={"X-Real-IP": "10.0.0.1"})
        assert first.status_code == 202
        world.clock.advance(seconds=20)
        early = await client.post("/auth/otp/send", json={"email": email}, headers={"X-Real-IP": "10.0.0.2"})
        assert early.status_code == 429 and early.json()["error"]["code"] == "rate_limited"
        assert 1 <= int(early.headers["retry-after"]) <= 41
        world.clock.advance(seconds=41)
        assert (await client.post("/auth/otp/send", json={"email": email})).status_code == 202
        world.clock.advance(seconds=61)
        assert (await client.post("/auth/otp/send", json={"email": email})).status_code == 202
    assert [m.to for m in world.email.sent] == [OWNER_EMAIL] * 3


async def test_otp_send_limited_per_ip_across_emails(client, world):
    for i in range(20):
        r = await client.post(
            "/auth/otp/send", json={"email": f"u{i:02d}@rada.example"}, headers={"X-Real-IP": "10.1.1.1"}
        )
        assert r.status_code == 202
    r = await client.post("/auth/otp/send", json={"email": "u99@rada.example"}, headers={"X-Real-IP": "10.1.1.1"})
    assert r.status_code == 429


async def test_login_limited_per_email_and_per_ip(client, world):
    for _ in range(5):
        r = await client.post(
            "/auth/staff/login",
            json={"email": "ghost@rada.example", "password": "x" * 12},
            headers={"X-Real-IP": "10.2.2.2"},
        )
        assert r.status_code == 401
    r = await client.post(
        "/auth/staff/login",
        json={"email": "ghost@rada.example", "password": "x" * 12},
        headers={"X-Real-IP": "10.2.2.3"},
    )
    assert r.status_code == 429
    for i in range(10):
        r = await client.post(
            "/auth/staff/login",
            json={"email": f"g{i}@rada.example", "password": "x" * 12},
            headers={"X-Real-IP": "10.2.2.9"},
        )
    r = await client.post(
        "/auth/staff/login", json={"email": "g99@rada.example", "password": "x" * 12}, headers={"X-Real-IP": "10.2.2.9"}
    )
    assert r.status_code == 429


async def test_api_class_per_user(client, world):
    tokens = await otp_login(client, world)
    statuses = [
        (await client.get("/me", headers={**bearer(tokens), "X-Real-IP": f"10.3.{i // 250}.{i % 250}"})).status_code
        for i in range(301)
    ]
    assert statuses[:300] == [200] * 300 and statuses[300] == 429


async def test_client_ip_ignores_spoofed_header_from_untrusted_peer():
    clock = FakeClock()
    settings = make_settings(api_trusted_proxies=[])
    from rada.identity.memory_store import MemoryIdentityStore
    from rada.identity.service import Identity
    from rada.identity.testing import FakeSms

    store = MemoryIdentityStore(clock)
    store.seed_user("owner_user", email=OWNER_EMAIL)
    app = FastAPI()
    identity = Identity(store, FakeSms(), settings, clock=clock, wordings=SeedWordings())
    install_security(app, settings=settings, identity=identity)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        for i in range(20):
            r = await c.post(
                "/auth/otp/send", json={"email": f"u{i:02d}@rada.example"}, headers={"X-Real-IP": f"10.5.5.{i}"}
            )
            assert r.status_code == 202
        r = await c.post("/auth/otp/send", json={"email": "u99@rada.example"}, headers={"X-Real-IP": "10.5.5.250"})
        assert r.status_code == 429


async def test_store_is_bounded_with_lru_eviction():
    clock = FakeClock()
    store = MemoryRateLimitStore(clock, max_keys=3)
    for k in ("a", "b", "c"):
        assert (await store.rate_limit_hit(k, 60, 1)).allowed
    assert not (await store.rate_limit_hit("a", 60, 1)).allowed
    assert (await store.rate_limit_hit("d", 60, 1)).allowed
    assert len(store.keys) == 3 and "b" not in store.keys and "a" in store.keys


async def test_sliding_window_retry_after_and_expiry():
    clock = FakeClock()
    store = MemoryRateLimitStore(clock)
    assert (await store.rate_limit_hit("k", 60, 2)).allowed
    clock.advance(seconds=10)
    assert (await store.rate_limit_hit("k", 60, 2)).allowed
    denied = await store.rate_limit_hit("k", 60, 2)
    assert not denied.allowed and denied.retry_after == 51
    clock.advance(seconds=51)
    assert (await store.rate_limit_hit("k", 60, 2)).allowed


async def test_escalation_halves_then_fifths_then_blocks_and_alerts():
    clock = FakeClock()
    alerts = []

    class Sink:
        async def security_alert(self, rule, severity, subject, payload):
            alerts.append((rule, subject, payload["level"]))
            return 1

    esc = Escalator(clock, sink=Sink())
    limiter = RateLimiter(MemoryRateLimitStore(clock), esc)
    ip = "10.7.7.7"
    assert esc.level(f"ip:{ip}") == "normal"
    for _ in range(20):
        await esc.record(f"ip:{ip}", 404, "GET /vehicles/{vehicle_id}")
    assert esc.level(f"ip:{ip}") == "elevated"
    decision = await limiter.check("api", {"ip": ip})
    assert decision.allowed
    for i in range(30):
        await esc.record(f"ip:{ip}", 403, f"GET /t{i}")
    assert esc.level(f"ip:{ip}") == "high" and alerts and alerts[-1][2] == "high"
    for _ in range(150):
        await esc.record(f"ip:{ip}", 401, "POST /auth/otp/verify")
    assert esc.level(f"ip:{ip}") == "blocked"
    d = await limiter.check("otp_send", {"ip": ip, "phone": "+254700000000"})
    assert not d.allowed and d.retry_after > 0
    clock.advance(seconds=901)
    assert esc.level(f"ip:{ip}") == "normal"


async def test_high_level_divides_limits_by_five():
    clock = FakeClock()
    esc = Escalator(clock)
    limiter = RateLimiter(MemoryRateLimitStore(clock), esc)
    ip = "10.8.8.8"
    for i in range(30):
        await esc.record(f"ip:{ip}", 404, f"GET /x{i}")
    allowed = 0
    for _ in range(10):
        if (await limiter.check("login", {"ip": ip})).allowed:
            allowed += 1
    assert allowed == 2


async def test_store_failure_fails_closed_for_auth_and_open_for_api():
    clock = FakeClock()

    class Broken:
        async def rate_limit_hit(self, key, window_seconds, limit):
            raise RuntimeError("db down")

    alerts = []

    class Sink:
        async def security_alert(self, rule, severity, subject, payload):
            alerts.append(rule)
            return 1

    limiter = RateLimiter(Broken(), Escalator(clock), sink=Sink())
    assert not (await limiter.check("otp_send", {"ip": "1.1.1.1"})).allowed
    assert not (await limiter.check("job_photo", {"ip": "1.1.1.1"})).allowed
    assert (await limiter.check("api", {"ip": "1.1.1.1"})).allowed
    assert alerts == ["rate_limit_store_down"] * 3, "a fail-closed refusal alerts as loudly as a fail-open pass"


async def test_a_failing_alert_sink_still_refuses_a_fail_closed_class_and_serves_an_open_one():
    class Broken:
        async def rate_limit_hit(self, key, window_seconds, limit):
            raise RuntimeError("db down")

    class DeadSink:
        async def security_alert(self, rule, severity, subject, payload):
            raise RuntimeError("alerts table down too")

    limiter = RateLimiter(Broken(), Escalator(FakeClock()), sink=DeadSink())
    refused = await limiter.check("job_identify", {"ip": "1.1.1.1"})
    assert not refused.allowed and refused.retry_after == 30
    assert (await limiter.check("api", {"ip": "1.1.1.1"})).allowed


def test_every_class_has_an_ip_or_principal_rule_and_auth_classes_fail_closed():
    for name, rules in CLASSES.items():
        assert any(r.dimension in ("ip", "user", "session", "device", "login_token") for r in rules), name
        assert all(r.limit > 0 and r.window_seconds > 0 for r in rules)
    assert {"otp_send", "otp_verify", "login", "totp", "step_up", "refresh", "lockout", "webhook"} <= FAIL_CLOSED
    assert "job_scan" in FAIL_CLOSED, "a typed IMEI is answered only behind its limit"
    assert "job_photo" in FAIL_CLOSED, "an upload decodes and stores up to 5 MiB, so it runs only behind its limit"
    assert "job_identify" in FAIL_CLOSED, "identify pairs a tracker to a job, so guessing runs only behind its limit"
    assert "export" in FAIL_CLOSED, "an export reads a whole range of records, so it runs only behind its limit"
    assert "phone_approve" in FAIL_CLOSED, "approving a phone hands it an account, so it never runs unlimited"
    assert "phone_decline" in FAIL_CLOSED, "declining a phone locks it for good, so it never runs unlimited"
    assert "phone_auto_approve" in FAIL_CLOSED, (
        "auto-approval lets new phones take an account unreviewed, so switching it never runs unlimited"
    )
    assert "deletion_request" in FAIL_CLOSED, (
        "a deletion request signs the member out everywhere, so it never runs unlimited"
    )
    assert "deletion_complete" in FAIL_CLOSED, "completing a deletion erases an account, so it never runs unlimited"
    assert "deletion_decline" in FAIL_CLOSED, (
        "declining a deletion answers a member for good, so it never runs unlimited"
    )
    assert "api" not in FAIL_CLOSED
    with pytest.raises(ValueError):
        RateLimiter.rules("nope")
    assert Decision(True).retry_after == 0


async def test_a_member_may_ask_for_deletion_three_times_an_hour():
    clock = FakeClock()
    limiter = RateLimiter(MemoryRateLimitStore(clock), Escalator(clock))
    who = {"user": "u-1", "ip": "1.2.3.4"}
    for _ in range(3):
        assert (await limiter.check("deletion_request", who)).allowed
    refused = await limiter.check("deletion_request", who)
    assert not refused.allowed and refused.retry_after > 0
    assert (await limiter.check("deletion_request", {"user": "u-2", "ip": "1.2.3.4"})).allowed


async def test_a_push_token_loop_spends_its_own_budget_and_leaves_the_api_budget_alone():
    clock = FakeClock()
    limiter = RateLimiter(MemoryRateLimitStore(clock), Escalator(clock))
    who = {"user": "u-1", "ip": "1.2.3.4"}
    for _ in range(20):
        assert (await limiter.check("push_token", who)).allowed
    refused = await limiter.check("push_token", who)
    assert not refused.allowed and refused.retry_after > 0
    assert (await limiter.check("api", who)).allowed
    assert (await limiter.check("push_token", {"user": "u-2", "ip": "5.6.7.8"})).allowed
    clock.advance(seconds=601)
    assert (await limiter.check("push_token", who)).allowed


async def test_disabled_limiter_allows_everything():
    clock = FakeClock()
    limiter = RateLimiter(MemoryRateLimitStore(clock), Escalator(clock), enabled=False)
    for _ in range(50):
        assert (await limiter.check("otp_send", {"phone": "+254700000000", "ip": "1.2.3.4"})).allowed


async def test_a_refusal_by_the_limiter_is_not_counted_as_a_failure():
    clock = FakeClock()
    esc = Escalator(clock)
    for _ in range(500):
        await esc.record("ip:10.9.9.9", 429, "PUT /me/push-token")
    assert esc.level("ip:10.9.9.9") == "normal"


async def test_a_block_that_has_ended_is_not_renewed_by_the_failures_that_earned_it():
    clock = FakeClock()
    esc = Escalator(clock)
    key = "ip:10.9.9.10"
    for _ in range(200):
        await esc.record(key, 401, "POST /auth/pin/verify")
    assert esc.level(key) == "blocked" and esc.blocked_for(key) > 0
    clock.advance(seconds=850)
    for _ in range(200):
        await esc.record(key, 401, "POST /auth/pin/verify")
    assert esc.level(key) == "blocked"
    clock.advance(seconds=51)
    assert esc.level(key) == "normal" and esc.blocked_for(key) == 0
    limiter = RateLimiter(MemoryRateLimitStore(clock), esc)
    assert (await limiter.check("api", {"ip": "10.9.9.10"})).allowed
