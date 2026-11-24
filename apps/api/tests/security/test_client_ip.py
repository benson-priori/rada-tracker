"""The client address behind the web apps' server side (the BFF): it calls the API on loopback and forwards the
browser's address in `X-Real-IP` and its `User-Agent`. Rate limits key on the forwarded address, `/sessions` shows the
forwarded agent, and only loopback can forward."""

import base64
import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime

import pytest
from pydantic import SecretStr, ValidationError
from starlette.requests import Request

from rada.adapters.clock.fake import FakeClock
from rada.api.security import deps
from rada.api.security.client_sig import mac, signed_address
from rada.api.security.deps import client_ip
from rada.core.settings import client_ip_keys
from tests.security.conftest import OTHER_OWNER_PHONE, OWNER_PHONE, bearer, make_settings

BROWSER = "Mozilla/5.0 (Linux; Android 14) Rada test"
NOW = datetime(2026, 10, 30, 21, 0, tzinfo=UTC)
T = int(NOW.timestamp())
SHARED_HOST = "198.51.100.7"
OWNER_KEY = secrets.token_urlsafe(32)
OFFICE_KEY = secrets.token_urlsafe(32)


def request_from(peer: str, **headers: str | None) -> Request:
    raw = [(k.replace("_", "-").lower().encode(), v.encode()) for k, v in headers.items() if v is not None]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": raw, "client": (peer, 40000)})


def keyed(**overrides):
    return make_settings(api_client_ip_keys=SecretStr(f"web-owner:{OWNER_KEY}, web-office:{OFFICE_KEY}"), **overrides)


def sig(address: str, *, kid: str = "web-owner", key: str = OWNER_KEY, t: int = T) -> str:
    message = f"rada-client-ip/v1\n{kid}\n{t}\n{address}".encode()
    digest = hmac.new(key.encode(), message, hashlib.sha256).digest()
    return f"v1;k={kid};t={t};s={base64.urlsafe_b64encode(digest).rstrip(b'=').decode()}"


def from_bff(address: str | None, signature: str | None, settings=None, peer: str = "127.0.0.1") -> str:
    request = request_from(peer, x_real_ip=SHARED_HOST, x_rada_client_ip=address, x_rada_client_sig=signature)
    return client_ip(request, settings or keyed(), FakeClock(NOW))


@pytest.fixture
def refusals(caplog):
    deps._signature_refused.cache_clear()
    caplog.set_level(logging.WARNING, logger="rada.api.security")
    yield caplog
    deps._signature_refused.cache_clear()


async def test_each_forwarded_address_has_its_own_bucket(client):
    for n in range(20):
        r = await client.post(
            "/auth/otp/send", json={"phone": f"+2547110000{n:02d}"}, headers={"X-Real-IP": "41.90.1.2"}
        )
        assert r.status_code == 202, (n, r.text)
    r = await client.post("/auth/otp/send", json={"phone": "+254711000099"}, headers={"X-Real-IP": "41.90.1.2"})
    assert r.status_code == 429
    r = await client.post("/auth/otp/send", json={"phone": "+254711000099"}, headers={"X-Real-IP": "41.90.7.8"})
    assert r.status_code == 202


async def test_sessions_show_the_browsers_agent_not_the_proxys(client, world):
    headers = {"X-Real-IP": "41.90.1.2", "User-Agent": BROWSER}
    await client.post("/auth/otp/send", json={"phone": OWNER_PHONE}, headers=headers)
    code = world.sms.sent[-1]["body"].split("Rada code: ")[1][:6]
    r = await client.post("/auth/otp/verify", json={"phone": OWNER_PHONE, "code": code}, headers=headers)
    items = (await client.get("/sessions", headers=bearer(r.json()))).json()["items"]
    assert [s["user_agent"] for s in items] == [BROWSER]


def test_a_trusted_peer_that_forwards_nothing_is_logged_once_and_keys_on_itself(caplog):
    deps._unforwarded.cache_clear()
    settings = make_settings()
    caplog.set_level(logging.WARNING, logger="rada.api.security")
    assert client_ip(request_from("127.0.0.1"), settings) == "127.0.0.1"
    assert client_ip(request_from("127.0.0.1", x_real_ip="not-an-address"), settings) == "127.0.0.1"
    assert client_ip(request_from("127.0.0.1", x_real_ip="41.90.1.2, 10.0.0.1"), settings) == "127.0.0.1"
    assert caplog.text.count("client_ip_unforwarded peer=127.0.0.1") == 1


def test_a_trusted_peer_forwards_one_normalised_address():
    settings = make_settings()
    assert client_ip(request_from("::1", x_real_ip=" 2001:DB8::1 "), settings) == "2001:db8::1"
    assert client_ip(request_from("41.90.1.2", x_real_ip="8.8.8.8"), settings) == "41.90.1.2"


@pytest.mark.parametrize("entry", ["10.0.0.5", "41.90.1.2", "localhost", "0.0.0.0", "::", "127.0.0.1/8", ""])
def test_only_loopback_addresses_may_forward(entry):
    with pytest.raises(ValidationError, match="loopback addresses only"):
        make_settings(api_trusted_proxies=[entry])


@pytest.mark.parametrize("entries", [[], ["127.0.0.1"], ["127.0.0.2", "::1"]])
def test_loopback_lists_are_accepted(entries):
    assert make_settings(api_trusted_proxies=entries).api_trusted_proxies == entries


async def test_a_second_phone_behind_the_same_forwarded_address_is_unaffected_by_the_first(client):
    for _ in range(3):
        await client.post("/auth/otp/send", json={"phone": OWNER_PHONE}, headers={"X-Real-IP": "41.90.1.2"})
    r = await client.post("/auth/otp/send", json={"phone": OWNER_PHONE}, headers={"X-Real-IP": "41.90.1.2"})
    assert r.status_code == 429
    r = await client.post("/auth/otp/send", json={"phone": OTHER_OWNER_PHONE}, headers={"X-Real-IP": "41.90.1.2"})
    assert r.status_code == 202


def test_the_signature_matches_the_vector_the_bff_suite_shares():
    key = hashlib.sha256(b"rada-client-ip test vector").hexdigest().encode()
    vectors = {
        "41.90.1.2": "e61Ca0h2eqhxMRaXegDTes2hJpEuR_4kXhHhHZ4i3Os",
        "2001:db8::1": "Wjbp53Q3BUhF-jzXDcJ-AwTp7Zut6sCo0v0PmEsh3i4",
    }
    for address, expected in vectors.items():
        assert mac(key, "test", "1700000000", address) == expected
        signature = f"v1;k=test;t=1700000000;s={expected}"
        assert signed_address(address, signature, {"test": key}, 1700000000.0) == address


@pytest.mark.parametrize("peer", ["127.0.0.1", "::1", "203.0.113.9"])
def test_a_signed_address_wins_over_the_shared_hosts(refusals, peer):
    assert from_bff("41.90.1.2", sig("41.90.1.2"), peer=peer) == "41.90.1.2"
    assert from_bff("41.90.7.8", sig("41.90.7.8", kid="web-office", key=OFFICE_KEY), peer=peer) == "41.90.7.8"
    assert refusals.text == ""


@pytest.mark.parametrize(("skew", "kept"), [(-60, True), (60, True), (-61, False), (61, False), (-86400, False)])
def test_a_signature_counts_for_a_minute_either_way(refusals, skew, kept):
    assert from_bff("41.90.1.2", sig("41.90.1.2", t=T + skew)) == ("41.90.1.2" if kept else SHARED_HOST)
    assert ("reason=stale" in refusals.text) is not kept


def _swap_last(signature: str) -> str:
    return signature[:-1] + ("A" if signature[-1] != "A" else "B")


REFUSED = [
    ("41.90.1.3", sig("41.90.1.2"), "bad_signature"),
    ("41.90.1.2", _swap_last(sig("41.90.1.2")), "bad_signature"),
    ("41.90.1.2", sig("41.90.1.2", kid="web-office", key=OWNER_KEY), "bad_signature"),
    ("41.90.1.2", sig("41.90.1.2", key=secrets.token_urlsafe(32)), "bad_signature"),
    ("41.90.1.2", sig("41.90.1.2", kid="web-gone"), "unknown_key"),
    ("41.90.1.2", sig("41.90.1.2").replace("v1;", "v2;"), "malformed"),
    ("41.90.1.2", sig("41.90.1.2").replace("v1;", "V1;"), "malformed"),
    ("41.90.1.2", sig("41.90.1.2") + "=", "malformed"),
    ("41.90.1.2", sig("41.90.1.2")[:-1], "malformed"),
    ("41.90.1.2", sig("41.90.1.2").replace(";", "; "), "malformed"),
    ("41.90.1.2", ";".join(reversed(sig("41.90.1.2").split(";"))), "malformed"),
    ("41.90.1.2", sig("41.90.1.2").replace(f"t={T}", f"t={T}.0"), "malformed"),
    ("41.90.1.2", "", "malformed"),
    ("1" * 65, sig("1" * 65), "malformed"),
    ("41.90.1.2, 10.0.0.1", sig("41.90.1.2, 10.0.0.1"), "bad_address"),
    ("fe80::1%eth0", sig("fe80::1%eth0"), "bad_address"),
    ("not-an-address", sig("not-an-address"), "bad_address"),
    ("", sig(""), "bad_address"),
]


@pytest.mark.parametrize(("address", "signature", "reason"), REFUSED)
def test_a_refused_signature_falls_back_to_the_proxys_address_and_says_why(refusals, address, signature, reason):
    assert from_bff(address, signature) == SHARED_HOST
    assert from_bff(address, signature, peer="203.0.113.9") == "203.0.113.9"
    assert refusals.text.count(f"client_ip_signature_refused reason={reason}") == 1


def test_an_unsigned_address_is_never_used(refusals):
    assert from_bff("41.90.1.2", None) == SHARED_HOST
    assert from_bff("41.90.1.2", None, peer="203.0.113.9") == "203.0.113.9"
    assert from_bff(None, sig("41.90.1.2")) == SHARED_HOST
    assert refusals.text.count("reason=half_signed") == 1


def test_an_api_without_keys_ignores_signed_headers_and_says_so_once(refusals):
    for settings in (make_settings(), make_settings(api_client_ip_keys=SecretStr(" "))):
        assert from_bff("41.90.1.2", sig("41.90.1.2"), settings) == SHARED_HOST
    assert refusals.text.count("reason=keys_unset") == 1


@pytest.mark.parametrize(
    ("sent", "canonical"),
    [("2001:DB8::1", "2001:db8::1"), ("2001:db8:0:0:0:0:0:1", "2001:db8::1"), ("::ffff:41.90.1.2", "41.90.1.2")],
)
def test_a_signed_address_comes_back_canonical(sent, canonical):
    assert from_bff(sent, sig(sent)) == canonical


def test_refusals_never_log_a_key_or_a_signature(refusals):
    signature = sig("41.90.1.2", t=T - 3600)
    for _ in range(3):
        from_bff("41.90.1.2", signature)
    from_bff("41.90.1.3", sig("41.90.1.2"))
    assert refusals.text.count("client_ip_signature_refused") == 2
    for secret in (OWNER_KEY, OFFICE_KEY, signature.rsplit("=", 1)[1], sig("41.90.1.2").rsplit("=", 1)[1]):
        assert secret not in refusals.text


async def test_each_user_behind_the_shared_host_has_their_own_bucket_and_a_forger_shares_the_hosts(client, world):
    world.settings.api_client_ip_keys = SecretStr(f"web-owner:{OWNER_KEY}")
    t = int(world.clock.now().timestamp())

    def signed(address: str) -> dict[str, str]:
        return {"X-Real-IP": SHARED_HOST, "X-Rada-Client-IP": address, "X-Rada-Client-Sig": sig(address, t=t)}

    for n in range(20):
        r = await client.post("/auth/otp/send", json={"phone": f"+2547110000{n:02d}"}, headers=signed("41.90.1.2"))
        assert r.status_code == 202, (n, r.text)
    r = await client.post("/auth/otp/send", json={"phone": "+254711000099"}, headers=signed("41.90.1.2"))
    assert r.status_code == 429
    r = await client.post("/auth/otp/send", json={"phone": "+254711000099"}, headers=signed("41.90.7.8"))
    assert r.status_code == 202
    for n in range(20):
        forged = {"X-Real-IP": SHARED_HOST, "X-Rada-Client-IP": f"41.91.0.{n}"}
        r = await client.post("/auth/otp/send", json={"phone": f"+2547120000{n:02d}"}, headers=forged)
        assert r.status_code == 202, (n, r.text)
    r = await client.post("/auth/otp/send", json={"phone": "+254712000099"}, headers={"X-Real-IP": SHARED_HOST})
    assert r.status_code == 429


KEY_A, KEY_B = secrets.token_urlsafe(32), secrets.token_urlsafe(32)


@pytest.mark.parametrize(
    ("raw", "rule"),
    [
        (f"web-owner{KEY_A}", "kid:secret pairs"),
        (f"Web-Owner:{KEY_A}", "kid:secret pairs"),
        (f":{KEY_A}", "kid:secret pairs"),
        (f"{'k' * 33}:{KEY_A}", "kid:secret pairs"),
        (f"web-owner:{KEY_A},", "kid:secret pairs"),
        (f"web-owner:{KEY_A[:31]}", "32 to 256"),
        (f"web-owner:{KEY_A[:20]} {KEY_A[20:]}", "32 to 256"),
        (f"web-owner:{KEY_A}{chr(233)}", "32 to 256"),
        (f"web-owner:{KEY_A * 7}", "32 to 256"),
        (f"web-owner:{KEY_A},web-owner:{KEY_B}", "a kid twice"),
        (",".join(f"web-{n}:{KEY_A}" for n in range(5)), "at most 4 keys"),
    ],
)
def test_client_ip_keys_refuse_a_bad_list_without_echoing_it(raw, rule):
    with pytest.raises(ValidationError, match=rule) as e:
        make_settings(api_client_ip_keys=raw)
    assert KEY_A[:20] not in str(e.value) and KEY_B not in str(e.value)


@pytest.mark.parametrize(
    ("raw", "kids"),
    [
        (None, []),
        ("", []),
        ("  ", []),
        (f"web-owner:{KEY_A}", ["web-owner"]),
        (f" web-owner:{KEY_A} , web-office:{KEY_B} ", ["web-owner", "web-office"]),
        (",".join(f"web-{n}:{KEY_A}" for n in range(4)), ["web-0", "web-1", "web-2", "web-3"]),
    ],
)
def test_client_ip_keys_accept_up_to_four_pairs(raw, kids):
    settings = make_settings(api_client_ip_keys=raw)
    assert list(client_ip_keys(settings.api_client_ip_keys)) == kids
