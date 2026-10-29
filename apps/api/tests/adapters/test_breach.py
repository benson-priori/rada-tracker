import hashlib

import pytest

from rada.adapters.breach import (
    BreachCheckPermanent,
    BreachCheckTemporary,
    FakeBreachedPasswordChecker,
    HibpBreachedPasswordChecker,
    select,
)
from rada.adapters.breach.hibp import HEALTH_PREFIX, parse_range
from rada.adapters.breach.port import BreachedPasswordChecker, sha1_prefix_suffix
from rada.adapters.errors import AdapterConfigError
from rada.core.settings import Settings
from tests.adapters.replay import ReplayTransport

PROBE = "correct horse battery staple"
OTHER_SUFFIX = "0" * 35
RANGE_URL = "https://api.pwnedpasswords.com/range/"


def suffix_of(password: str) -> tuple[str, str]:
    digest = hashlib.sha1(password.encode()).hexdigest().upper()
    return digest[:5], digest[5:]


def range_response(body: str, status: int = 200, headers: dict[str, str] | None = None, prefix: str = "") -> dict:
    prefix = prefix or suffix_of(PROBE)[0]
    return {
        "request": {"method": "GET", "url": RANGE_URL + prefix, "headers_present": ["User-Agent", "Add-Padding"]},
        "response": {"status": status, "headers": headers or {"content-type": "text/plain"}, "text": body},
    }


def lines(*entries: tuple[str, int]) -> str:
    return "".join(f"{suffix}:{count}\r\n" for suffix, count in entries)


def test_sha1_split_matches_the_k_anonymity_scheme():
    for password in (PROBE, "a", "another passphrase"):
        prefix, suffix = sha1_prefix_suffix(password)
        assert len(prefix) == 5 and len(suffix) == 35
        assert prefix + suffix == hashlib.sha1(password.encode()).hexdigest().upper()
        assert prefix.isupper() and all(c in "0123456789ABCDEF" for c in prefix)


def test_parse_range_reads_suffix_count_lines_and_ignores_junk():
    _, suffix = suffix_of(PROBE)
    body = lines((OTHER_SUFFIX, 1), (suffix, 42)) + "\nbroken line\nABC:not-a-number\n"
    assert parse_range(body) == {OTHER_SUFFIX: 1, suffix: 42}


async def test_hibp_sends_only_the_prefix_with_padding_and_reports_a_breached_password():
    prefix, suffix = suffix_of(PROBE)
    t = ReplayTransport()
    t.feed([range_response(lines((OTHER_SUFFIX, 1), (suffix, 42)))])
    checker = HibpBreachedPasswordChecker(transport=t)
    assert await checker.is_breached(PROBE) is True
    request = t.played[0]
    assert request.url.path == f"/range/{prefix}", "only the five-character prefix may leave the process"
    assert suffix not in str(request.url) and PROBE not in str(request.url)
    assert request.headers["add-padding"] == "true"
    assert request.headers["user-agent"].startswith("rada/")
    assert t.exhausted()


async def test_hibp_returns_the_count_for_reporting():
    _, suffix = suffix_of(PROBE)
    t = ReplayTransport()
    t.feed([range_response(lines((suffix, 1234)))])
    assert await HibpBreachedPasswordChecker(transport=t).breach_count(PROBE) == 1234


async def test_a_suffix_absent_from_the_range_is_not_breached():
    t = ReplayTransport()
    t.feed([range_response(lines((OTHER_SUFFIX, 7)))])
    assert await HibpBreachedPasswordChecker(transport=t).is_breached(PROBE) is False


async def test_padding_lines_with_zero_count_are_not_breaches():
    _, suffix = suffix_of(PROBE)
    t = ReplayTransport()
    t.feed([range_response(lines((OTHER_SUFFIX, 3), (suffix, 0)))])
    assert await HibpBreachedPasswordChecker(transport=t).is_breached(PROBE) is False


async def test_outage_is_temporary_so_the_caller_can_choose_to_fail_closed():
    t = ReplayTransport()
    t.feed([range_response("Service Unavailable", 503, {"content-type": "text/html", "Retry-After": "20"})])
    with pytest.raises(BreachCheckTemporary) as e:
        await HibpBreachedPasswordChecker(transport=t).is_breached(PROBE)
    assert e.value.code == "http_503" and e.value.retry_after == 20.0


async def test_empty_body_is_permanent_not_a_clean_password():
    t = ReplayTransport()
    t.feed([range_response("")])
    with pytest.raises(BreachCheckPermanent) as e:
        await HibpBreachedPasswordChecker(transport=t).is_breached(PROBE)
    assert e.value.code == "bad_range_response"


async def test_healthcheck_probes_a_fixed_prefix_and_reports_both_states():
    t = ReplayTransport()
    checker = HibpBreachedPasswordChecker(transport=t)
    t.feed([range_response(lines((OTHER_SUFFIX, 1)), prefix=HEALTH_PREFIX)])
    ok = await checker.healthcheck()
    assert ok.ok is True and ok.adapter == "hibp" and "suffixes" in ok.detail
    assert t.played[0].url.path == f"/range/{HEALTH_PREFIX}", "the probe must not depend on a real password"
    t.feed([range_response("Service Unavailable", 503, {"content-type": "text/html"}, prefix=HEALTH_PREFIX)])
    bad = await checker.healthcheck()
    assert bad.ok is False and "http_503" in bad.detail


async def test_empty_password_is_rejected_before_any_call():
    t = ReplayTransport()
    with pytest.raises(BreachCheckPermanent) as e:
        await HibpBreachedPasswordChecker(transport=t).is_breached("")
    assert e.value.code == "empty_password" and t.played == []


async def test_fake_knows_a_small_list_and_can_fail_on_demand():
    fake = FakeBreachedPasswordChecker()
    assert await fake.is_breached("password") is True
    assert await fake.is_breached(PROBE) is False
    fake.add(PROBE)
    assert await fake.is_breached(PROBE) is True
    assert fake.checks == 3
    fake.fail_next("temporary")
    with pytest.raises(BreachCheckTemporary):
        await fake.is_breached("anything")


def test_select_defaults_to_fake_and_builds_hibp_on_request():
    assert isinstance(select(Settings(_env_file=None)), FakeBreachedPasswordChecker)
    assert isinstance(select(Settings(breached_password_checker="hibp", _env_file=None)), HibpBreachedPasswordChecker)
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(breached_password_checker="dehashed", _env_file=None))
    assert "fake, hibp" in str(e.value)


def test_select_refuses_the_fake_checker_in_production():
    """Unlike a fake SMS gateway or payment source, a fake breach check fails silently: everything looks green
    while known-breached staff passwords are accepted, so the template alone is not enough to rely on."""
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(environment="production", breached_password_checker="fake", _env_file=None))
    assert e.value.code == "fake_breach_checker_in_production" and "hibp" in str(e.value)
    for spelling in ("Production", " PRODUCTION "):
        with pytest.raises(AdapterConfigError) as e:
            select(Settings(environment=spelling, breached_password_checker="fake", _env_file=None))
        assert e.value.code == "fake_breach_checker_in_production", (
            "the guard compares a normalised value; if ops ever drops that normalisation this guard "
            "stops firing silently, which is the failure this case exists to catch"
        )
    assert isinstance(
        select(Settings(environment="production", breached_password_checker="hibp", _env_file=None)),
        HibpBreachedPasswordChecker,
    )
    assert isinstance(select(Settings(environment="dev", _env_file=None)), FakeBreachedPasswordChecker)


BREACHED = "Tr0ub4dor&3"


class BreachCheckerContract:
    """Every BreachedPasswordChecker passes this unchanged.

    `checker(breached, probe)` returns a checker that holds `breached` as known-breached and is ready to
    answer one check of `probe`; `outage()` returns one whose next check meets a provider outage.
    """

    def checker(self, breached: list[str], probe: str | None) -> BreachedPasswordChecker:
        raise NotImplementedError

    def outage(self) -> BreachedPasswordChecker:
        raise NotImplementedError

    async def test_a_known_breached_password_is_breached(self):
        assert await self.checker([BREACHED], BREACHED).is_breached(BREACHED) is True

    async def test_a_password_absent_from_the_list_is_not_breached(self):
        assert await self.checker([BREACHED], PROBE).is_breached(PROBE) is False

    async def test_an_empty_password_is_permanent_before_any_call(self):
        with pytest.raises(BreachCheckPermanent) as e:
            await self.checker([], None).is_breached("")
        assert e.value.code == "empty_password"

    async def test_an_outage_is_temporary_so_the_caller_chooses_fail_open_or_closed(self):
        with pytest.raises(BreachCheckTemporary):
            await self.outage().is_breached(PROBE)

    async def test_healthcheck_is_truthful(self):
        checker = self.checker([], HEALTH_PREFIX)
        health = await checker.healthcheck()
        assert health.ok and health.adapter == checker.name


class TestHibpContract(BreachCheckerContract):
    def checker(self, breached: list[str], probe: str | None) -> BreachedPasswordChecker:
        t = ReplayTransport()
        if probe == HEALTH_PREFIX:
            t.feed([range_response(lines((OTHER_SUFFIX, 1)), prefix=HEALTH_PREFIX)])
        elif probe is not None:
            prefix = suffix_of(probe)[0]
            hits = [(suffix_of(p)[1], 3) for p in breached if suffix_of(p)[0] == prefix]
            t.feed([range_response(lines(*hits, (OTHER_SUFFIX, 1)), prefix=prefix)])
        return HibpBreachedPasswordChecker(transport=t)

    def outage(self) -> BreachedPasswordChecker:
        t = ReplayTransport()
        t.feed([range_response("Service Unavailable", 503, {"content-type": "text/html"})])
        return HibpBreachedPasswordChecker(transport=t)


class TestFakeBreachContract(BreachCheckerContract):
    def checker(self, breached: list[str], probe: str | None) -> BreachedPasswordChecker:
        return FakeBreachedPasswordChecker(known=breached)

    def outage(self) -> BreachedPasswordChecker:
        fake = FakeBreachedPasswordChecker()
        fake.fail_next("temporary")
        return fake
