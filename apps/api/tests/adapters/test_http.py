import ast
import asyncio

import httpx
import pytest

from rada.adapters import http
from rada.adapters.errors import AdapterConfigError, Indeterminate, Permanent, Temporary
from rada.core.settings import ROOT

ALLOW = {"api.example.test"}


@pytest.mark.parametrize(
    "url, allow",
    [
        ("https://api.example.test/v1", ALLOW),
        ("https://API.Example.Test", ALLOW),
        ("http://127.0.0.1:8080", {"127.0.0.1"}),
        ("http://localhost:8080/nominatim", {"localhost"}),
        ("https://[::1]:8443/", {"::1"}),
    ],
)
def test_check_url_accepts_allowlisted_https_and_loopback_http(url, allow):
    assert http.check_url(url, allow) == url


@pytest.mark.parametrize(
    "url, allow, code",
    [
        ("http://api.example.test", ALLOW, "bad_base_url"),
        ("https://169.254.169.254/latest/meta-data/", {"169.254.169.254"}, "bad_base_url"),
        ("https://10.0.0.5/", {"10.0.0.5"}, "bad_base_url"),
        ("https://user:pw@api.example.test", ALLOW, "bad_base_url"),
        ("file:///etc/passwd", ALLOW, "bad_base_url"),
        ("gopher://api.example.test/", ALLOW, "bad_base_url"),
        ("https:///nohost", ALLOW, "bad_base_url"),
        ("https://evil.example.test", ALLOW, "host_not_allowed"),
        ("https://api.example.test.evil.net", ALLOW, "host_not_allowed"),
        ("https://2130706433/", {"2130706433"}, "bad_base_url"),
        ("https://127.1/", {"127.1"}, "bad_base_url"),
        ("https://0x7f.0.0.1/", {"0x7f.0.0.1"}, "bad_base_url"),
        ("https://0251.0376.0251.0376/", {"0251.0376.0251.0376"}, "bad_base_url"),
    ],
)
def test_check_url_rejects_unsafe_or_unlisted(url, allow, code):
    with pytest.raises(AdapterConfigError) as e:
        http.check_url(url, allow)
    assert e.value.code == code


def test_a_refused_url_is_echoed_without_its_userinfo():
    with pytest.raises(AdapterConfigError) as e:
        http.check_url("ftp://user:hunter2@host.example.test/x", {"host.example.test"})
    assert "hunter2" not in str(e.value) and "user" not in str(e.value) and "host.example.test" in str(e.value)


def test_a_numeric_label_inside_a_real_hostname_is_still_a_hostname():
    assert http.check_url("https://123.example.test/", {"123.example.test"}) == "https://123.example.test/"


def test_client_is_hardened():
    c = http.client("https://api.example.test", ALLOW)
    assert c.follow_redirects is False
    assert c.trust_env is False
    assert c.timeout.connect == 2.0 and c.timeout.read == 10.0


def _transport(handler):
    return httpx.MockTransport(handler)


async def test_request_hook_blocks_hosts_outside_the_allowlist_even_with_a_mock_transport():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"ok": True})

    async with http.client("https://api.example.test", ALLOW, transport=_transport(handler)) as c:
        r = await http.request(c, "GET", "/status")
        assert r.json() == {"ok": True}
        with pytest.raises(http.SsrfBlocked):
            await http.request(c, "GET", "https://169.254.169.254/latest/meta-data/")
        with pytest.raises(http.SsrfBlocked):
            await http.request(c, "GET", "https://other.example.test/x")
    assert seen == ["https://api.example.test/status"]


class FamT(Temporary):
    code = "fam_t"


class FamP(Permanent):
    code = "fam_p"


class FamI(Indeterminate):
    code = "fam_i"


FAM = http.ErrorFamily(FamT, FamP, FamI)


@pytest.mark.parametrize(
    "exc, method, expected, code",
    [
        (httpx.ConnectError, "POST", FamT, "connect_failed"),
        (httpx.ConnectTimeout, "POST", FamT, "connect_failed"),
        (httpx.PoolTimeout, "GET", FamT, "connect_failed"),
        (httpx.WriteTimeout, "POST", FamT, "write_failed"),
        (httpx.ReadTimeout, "POST", FamI, "response_lost"),
        (httpx.RemoteProtocolError, "POST", FamI, "response_lost"),
        (httpx.ReadTimeout, "GET", FamT, "response_lost"),
        (httpx.DecodingError, "GET", FamP, "http_error"),
    ],
)
async def test_transport_failures_map_to_the_right_outcome_class(exc, method, expected, code):
    def handler(request):
        raise exc("boom", request=request)

    async with http.client("https://api.example.test", ALLOW, transport=_transport(handler)) as c:
        with pytest.raises(expected) as e:
            await http.request(c, method, "/x", errors=FAM)
    assert e.value.code == code
    assert not isinstance(e.value, httpx.HTTPError)


@pytest.mark.parametrize(
    "status, headers, expected, code, retry_after",
    [
        (503, {"Retry-After": "7"}, FamT, "http_503", 7),
        (503, {"Retry-After": "0"}, FamT, "http_503", 1),
        (503, {"Retry-After": "2.5"}, FamT, "http_503", 3),
        (503, {"Retry-After": "-3"}, FamT, "http_503", 1),
        (503, {"Retry-After": "100000"}, FamT, "http_503", 86_400),
        (503, {"Retry-After": "inf"}, FamT, "http_503", 86_400),
        (503, {"Retry-After": "1e400"}, FamT, "http_503", 86_400),
        (503, {"Retry-After": "nan"}, FamT, "http_503", None),
        (429, {}, FamT, "http_429", None),
        (
            500,
            {"Retry-After": "Wed, 21 Oct 2026 08:28:00 GMT", "Date": "Wed, 21 Oct 2026 07:28:00 GMT"},
            FamT,
            "http_500",
            3600,
        ),
        (
            503,
            {"Retry-After": "Wed, 21 Oct 2026 07:27:00 GMT", "Date": "Wed, 21 Oct 2026 07:28:00 GMT"},
            FamT,
            "http_503",
            1,
        ),
        (503, {"Retry-After": "next tuesday", "Date": "Wed, 21 Oct 2026 07:28:00 GMT"}, FamT, "http_503", None),
        (404, {}, FamP, "http_404", None),
        (401, {}, FamP, "http_401", None),
        (302, {"Location": "https://evil.example.test"}, FamP, "http_302", None),
        (501, {}, FamP, "http_501", None),
    ],
)
async def test_statuses_map_to_the_right_outcome_class(status, headers, expected, code, retry_after):
    def handler(request):
        return httpx.Response(status, headers=headers, text="x")

    async with http.client("https://api.example.test", ALLOW, transport=_transport(handler)) as c:
        with pytest.raises(expected) as e:
            await http.request(c, "GET", "/x", errors=FAM)
    assert e.value.code == code
    assert e.value.retry_after == retry_after and type(e.value.retry_after) is type(retry_after)
    assert e.value.detail == {"status": status}


@pytest.mark.parametrize(
    "status, expected",
    [
        (500, FamI),
        (502, FamI),
        (504, FamI),
        (503, FamT),
        (429, FamT),
        (408, FamT),
        (425, FamT),
        (400, FamP),
    ],
)
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_an_ambiguous_5xx_to_a_non_safe_request_may_have_happened(method, status, expected):
    """A gateway can time out upstream after the provider acted, so the SMS may be out: never resend it."""

    def handler(request):
        return httpx.Response(status, text="x")

    async with http.client("https://api.example.test", ALLOW, transport=_transport(handler)) as c:
        with pytest.raises(expected) as e:
            await http.request(c, method, "/x", errors=FAM)
    assert type(e.value) is expected and e.value.code == f"http_{status}"


async def test_a_trickled_answer_is_cut_at_the_attempt_deadline():
    class Trickle(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(50):
                await asyncio.sleep(0.02)
                yield b"x"

    def handler(request):
        return httpx.Response(200, stream=Trickle())

    async with http.client("https://api.example.test", ALLOW, transport=_transport(handler)) as c:
        with pytest.raises(FamT) as safe:
            await http.request(c, "GET", "/x", errors=FAM, deadline=0.1)
        with pytest.raises(FamI) as unsafe:
            await http.request(c, "POST", "/x", errors=FAM, deadline=0.1)
    assert safe.value.code == unsafe.value.code == "deadline_exceeded"


async def test_raise_for_status_can_be_deferred_so_adapters_read_error_bodies():
    def handler(request):
        return httpx.Response(400, json={"errorCode": "400.002.02"})

    async with http.client("https://api.example.test", ALLOW, transport=_transport(handler)) as c:
        r = await http.request(c, "POST", "/x", raise_for_status=False)
        assert r.status_code == 400 and r.json()["errorCode"] == "400.002.02"


def test_json_body_rejects_non_json_as_permanent():
    with pytest.raises(Permanent) as e:
        http.json_body(httpx.Response(200, text="<html>"))
    assert e.value.code == "bad_provider_json"


def test_only_the_http_module_constructs_async_clients():
    offenders = []
    for path in (ROOT / "rada").rglob("*.py"):
        if path == ROOT / "rada" / "adapters" / "http.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                target = node.func
                name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
                if name in ("AsyncClient", "Client") and "httpx" in ast.dump(target):
                    offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"build outbound clients only through rada.adapters.http.client: {offenders}"
