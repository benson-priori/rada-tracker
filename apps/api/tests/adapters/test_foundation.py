import asyncio
import json
import math
import random
from datetime import UTC, datetime
from pathlib import Path

import pytest
from hypothesis import given, strategies as st

from rada.adapters import startup
from rada.adapters.cache import MemoryCacheStore
from rada.adapters.clock import FakeClock, SystemClock, select as select_clock
from rada.adapters.errors import (
    RETRY_AFTER_MAX_SECONDS,
    AdapterConfigError,
    HealthResult,
    Indeterminate,
    Permanent,
    Temporary,
)
from rada.adapters.ratelimit import RateLimited, TokenBucket
from rada.adapters.registry import Registry
from rada.adapters.retry import NO_RETRY, RetryPolicy, retrying
from rada.adapters.validation import DAMM, damm_digit, damm_ok, idempotency_key_ok, lure
from rada.core.settings import Settings


def test_fake_clock_is_controllable_and_monotonic():
    c = FakeClock(datetime(2026, 10, 16, 0, 0, tzinfo=UTC))
    m0 = c.monotonic()
    c.advance(90)
    assert c.now() == datetime(2026, 10, 16, 0, 1, 30, tzinfo=UTC)
    assert c.monotonic() == m0 + 90
    with pytest.raises(ValueError):
        c.advance(-1)
    with pytest.raises(ValueError):
        c.set(datetime(2020, 1, 1, tzinfo=UTC))
    with pytest.raises(ValueError):
        FakeClock(datetime(2026, 1, 1))


async def test_fake_clock_sleep_advances_without_waiting():
    c = FakeClock()
    before = c.monotonic()
    await c.sleep(3600)
    assert c.monotonic() == before + 3600 and c.sleeps == [3600]


def test_system_clock_is_the_default_selection():
    c = select_clock(Settings())
    assert isinstance(c, SystemClock)
    assert c.now().tzinfo is UTC


async def test_retry_retries_temporary_only_with_bounded_jittered_backoff():
    clock = FakeClock()
    calls = 0

    async def flaky():
        nonlocal calls
        calls += 1
        if calls < 3:
            raise Temporary("t")
        return "ok"

    policy = RetryPolicy(attempts=3, base_delay=0.2, multiplier=2.0, max_delay=2.0, jitter=0.5)
    assert await retrying(flaky, policy, clock, rng=random.Random(1)) == "ok"
    assert calls == 3
    assert len(clock.sleeps) == 2
    assert 0.1 <= clock.sleeps[0] <= 0.3 and 0.2 <= clock.sleeps[1] <= 0.6


async def test_retry_gives_up_after_attempts_and_raises_the_last_temporary():
    clock = FakeClock()

    async def always():
        raise Temporary("down")

    with pytest.raises(Temporary):
        await retrying(always, RetryPolicy(attempts=2, jitter=0), clock)
    assert clock.sleeps == [0.2]


@pytest.mark.parametrize("exc", [Permanent("p"), Indeterminate("i")])
async def test_retry_never_retries_permanent_or_indeterminate(exc):
    clock = FakeClock()
    calls = 0

    async def once():
        nonlocal calls
        calls += 1
        raise exc

    with pytest.raises(type(exc)):
        await retrying(once, RetryPolicy(attempts=5), clock)
    assert calls == 1 and clock.sleeps == []


async def test_retry_honours_retry_after_but_not_beyond_the_cap():
    clock = FakeClock()
    calls = 0

    async def throttled():
        nonlocal calls
        calls += 1
        raise Temporary("429", retry_after=3.0 if calls == 1 else 60.0)

    with pytest.raises(Temporary) as e:
        await retrying(throttled, RetryPolicy(attempts=5, max_retry_after=5.0), clock)
    assert e.value.retry_after == 60.0
    assert calls == 2 and clock.sleeps == [3.0]


@pytest.mark.parametrize(
    "key, ok",
    [
        ("notif:1001", True),
        ("a" * 128, True),
        ("a.b_c-d:E9", True),
        ("a" * 129, False),
        ("", False),
        ("notif:1001\n", False),
        ("\nnotif:1001", False),
        ("notif:1001\r", False),
        ("has space", False),
        (None, False),
    ],
)
def test_the_idempotency_key_grammar_is_the_databases_with_no_trailing_newline(key, ok):
    assert idempotency_key_ok(key) is ok


@pytest.mark.parametrize(
    ("text", "allowed", "reason"),
    [
        ("paybill 4123456, account 048215", [], "phone_shaped"),
        ("paybill 4123456, account 048215", [(8, 15)], None),
        ("4123456.", [(0, 7)], None),
        ("paybill 4123456 7", [(8, 15)], "phone_shaped"),
        ("1 4123456", [(2, 9)], "phone_shaped"),
        ("4123 456", [(0, 4), (5, 8)], "phone_shaped"),
        ("4123456 or 0712345678", [(0, 7)], "phone_shaped"),
        ("4123456 at www.evil.com", [(0, 7)], "link"),
    ],
)
def test_lure_passes_over_a_vetted_number_only_while_no_other_digit_runs_into_it(text, allowed, reason):
    assert lure(text, allowed) == reason


INVITE = "https://app.rada.co.ke/invite#Ab3_9-1234567xyzQ"


@pytest.mark.parametrize(
    ("text", "allowed", "reason"),
    [
        (f"Open {INVITE} and sign in.", [], "phone_shaped"),
        (f"Open {INVITE} and sign in.", [(5, 5 + len(INVITE))], None),
        (f"Open {INVITE}", [(5, 5 + len(INVITE))], None),
        (f"Open {INVITE}.evil.com and sign in.", [(5, 5 + len(INVITE))], "link"),
        (f"Open x.{INVITE} and sign in.", [(7, 7 + len(INVITE))], "link"),
        (f"Open {INVITE} or www.evil.com", [(5, 5 + len(INVITE))], "link"),
        (f"Open {INVITE}-1 now", [(5, 5 + len(INVITE))], None),
        (f"Open {INVITE[:-4]}89 now", [(5, 5 + len(INVITE) - 4)], "phone_shaped"),
        (f"Open {INVITE} and sign in.", [(6, 5 + len(INVITE))], "link"),
        ("Open https://app.rada.co.ke/invite and sign in.", [(5, 34)], None),
        ("Open https://app.rada.co.ke/invite and sign in.", [(5, 20)], "link"),
    ],
)
def test_lure_passes_over_a_vetted_link_only_while_nothing_outside_its_span_joins_it(text, allowed, reason):
    assert lure(text, allowed) == reason


DAMM_VECTORS = json.loads((Path(__file__).parent / "vectors" / "damm.json").read_text(encoding="utf-8"))


def test_the_damm_table_catches_every_wrong_digit_and_every_swap_of_neighbours():
    digits = range(10)
    assert all(sorted(row) == list(digits) for row in DAMM)
    assert all(sorted(DAMM[i][j] for i in digits) == list(digits) for j in digits)
    assert all(DAMM[i][i] == 0 for i in digits)
    assert all(DAMM[DAMM[c][a]][b] != DAMM[DAMM[c][b]][a] for c in digits for a in digits for b in digits if a != b)


def test_damm_check_digits_match_the_shared_vectors_which_read_every_cell_of_the_table():
    pairs = DAMM_VECTORS["anchor"] + DAMM_VECTORS["every_cell"]
    assert all(damm_digit(body) == check for body, check in pairs)
    assert {(DAMM[0][int(b[0])], int(b[1])) for b, _ in DAMM_VECTORS["every_cell"]} == {
        (i, j) for i in range(10) for j in range(10)
    }
    assert all(damm_ok(n) for n in DAMM_VECTORS["accounts"])
    assert not any(damm_ok(n) for n in DAMM_VECTORS["invalid"])


@pytest.mark.parametrize("number", [*DAMM_VECTORS["refused"], 5724, None])
def test_damm_ok_refuses_anything_but_ascii_digits_with_a_check_digit(number):
    assert damm_ok(number) is False


@pytest.mark.parametrize("digits", ["57 2", "-1", chr(0xFF15) + "72"])
def test_damm_digit_takes_ascii_digits_only(digits):
    with pytest.raises(ValueError):
        damm_digit(digits)


@pytest.mark.parametrize(
    "given_seconds, stored",
    [
        (None, None),
        (math.nan, None),
        (0, 1),
        (0.2, 1),
        (1.0, 1),
        (2.5, 3),
        (86_400, 86_400),
        (86_400.5, 86_400),
        (math.inf, 86_400),
        (-math.inf, 1),
    ],
)
def test_retry_after_is_whole_seconds_the_outbox_accepts(given_seconds, stored):
    assert Temporary("t", retry_after=given_seconds).retry_after == stored


@given(st.none() | st.floats() | st.integers(min_value=-(10**12), max_value=10**12))
def test_no_error_class_can_carry_a_retry_after_the_outbox_refuses(seconds):
    for family in (Temporary, Permanent, Indeterminate, RateLimited):
        r = family("t", retry_after=seconds).retry_after
        if seconds is None or math.isnan(seconds):
            assert r is None
        else:
            assert type(r) is int and 1 <= r <= RETRY_AFTER_MAX_SECONDS


async def test_no_retry_policy_is_a_single_attempt():
    calls = 0

    async def f():
        nonlocal calls
        calls += 1
        raise Temporary("t")

    with pytest.raises(Temporary):
        await retrying(f, NO_RETRY, FakeClock())
    assert calls == 1
    with pytest.raises(ValueError):
        RetryPolicy(attempts=0)


def test_token_bucket_reserves_slots_and_refuses_beyond_max_wait():
    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=1.0, burst=2, clock=clock, max_wait=1.5)
    assert bucket.reserve() == 0 and bucket.reserve() == 0
    assert bucket.reserve() == pytest.approx(1.0)
    with pytest.raises(RateLimited) as e:
        bucket.reserve()
    assert e.value.retry_after == pytest.approx(2.0) and isinstance(e.value, Temporary)
    clock.advance(1.0)
    assert bucket.reserve() == pytest.approx(1.0)
    clock.advance(10)
    assert bucket.try_acquire() and bucket.try_acquire() and not bucket.try_acquire()
    with pytest.raises(ValueError):
        TokenBucket(0, 1, clock)


async def test_token_bucket_acquire_sleeps_for_its_slot_and_concurrent_waiters_queue():
    clock = FakeClock()
    bucket = TokenBucket(rate_per_second=2.0, burst=1, clock=clock, max_wait=5.0)
    await bucket.acquire()
    assert clock.sleeps == []
    await asyncio.gather(*(bucket.acquire() for _ in range(3)))
    assert clock.sleeps == pytest.approx([0.5, 1.0, 1.5])
    bucket = TokenBucket(rate_per_second=2.0, burst=1, clock=clock, max_wait=0.6)
    await bucket.acquire()
    results = await asyncio.gather(bucket.acquire(), bucket.acquire(), return_exceptions=True)
    assert results[0] is None and isinstance(results[1], RateLimited)


async def test_memory_cache_expires_by_clock_and_evicts_oldest():
    clock = FakeClock()
    store = MemoryCacheStore(clock, max_entries=2)
    await store.set("a", 1, ttl_seconds=10)
    await store.set("b", 2, ttl_seconds=10)
    assert await store.get("a") == 1
    clock.advance(11)
    assert await store.get("a") is None
    await store.set("c", 3, ttl_seconds=10)
    await store.set("d", 4, ttl_seconds=10)
    assert len(store) == 2 and await store.get("b") is None and await store.get("d") == 4
    await store.set("zero", 0, ttl_seconds=0)
    assert await store.get("zero") is None
    assert store.hits == 2 and store.misses == 3


def test_registry_lists_valid_names_on_unknown_selection():
    reg: Registry[str] = Registry("sms", "RADA_SMS_GATEWAY")
    reg.add("fake", lambda s: "fake-adapter")
    reg.add("africastalking", lambda s: "at-adapter")
    assert reg.names() == ("africastalking", "fake")
    assert reg.build("fake", Settings()) == "fake-adapter"
    with pytest.raises(AdapterConfigError) as e:
        reg.build("twilio", Settings())
    assert e.value.code == "unknown_adapter"
    assert "africastalking, fake" in str(e.value) and "RADA_SMS_GATEWAY" in str(e.value)
    with pytest.raises(ValueError):
        reg.add("fake", lambda s: "dup")


class Healthy:
    name = "healthy"

    async def healthcheck(self):
        return HealthResult(True, self.name, "fine", 3)


class Sick:
    name = "sick"

    async def healthcheck(self):
        raise RuntimeError("provider exploded")


class Slow:
    name = "slow"

    async def healthcheck(self):
        await asyncio.sleep(5)
        return HealthResult(True, self.name)


async def test_startup_gate_collects_failures_without_echoing_secrets_and_refuses_to_start():
    results = await startup.check_all([Healthy(), Sick(), Slow()], timeout=0.05)
    by_name = {r.adapter: r for r in results}
    assert by_name["healthy"].ok and by_name["healthy"].latency_ms == 3
    assert not by_name["sick"].ok and "provider exploded" in by_name["sick"].detail
    assert not by_name["slow"].ok and "exceeded" in by_name["slow"].detail
    with pytest.raises(startup.AdapterUnhealthy) as e:
        await startup.require_healthy([Healthy(), Sick()])
    assert e.value.detail == {"failed": ["sick"]}
    assert (await startup.require_healthy([Healthy()]))[0].ok


def test_settings_defaults_are_fakes_and_payment_sources_is_a_comma_list(monkeypatch):
    s = Settings()
    assert (s.sms_gateway, s.geocoder, s.payment_sources, s.push_gateway, s.breached_password_checker) == (
        "fake",
        "fake",
        ["fake"],
        "none",
        "fake",
    )
    monkeypatch.setenv("RADA_PAYMENT_SOURCES", "daraja, fake,")
    monkeypatch.setenv("RADA_AT_API_KEY", "not-a-real-key-value")
    s = Settings()
    assert s.payment_sources == ["daraja", "fake"]
    assert "not-a-real" not in repr(s.at_api_key) and s.at_api_key.get_secret_value() == "not-a-real-key-value"
