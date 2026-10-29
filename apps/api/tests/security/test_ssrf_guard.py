"""SSRF guard on the adapter HTTP factory (track A code, track C assertion). Enforces REVIEW R7.1, R7.2."""

import httpx
import pytest

http = pytest.importorskip("rada.adapters.http")
from rada.adapters.errors import AdapterConfigError  # noqa: E402

ALLOW = {"api.safaricom.co.ke", "sandbox.safaricom.co.ke"}


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "https://1.2.3.4/",
        "https://[::1]/",
        "ftp://api.safaricom.co.ke/",
        "https://user:pw@api.safaricom.co.ke/",
        "https://evil.example/",
        "http://api.safaricom.co.ke/",
        "https://api.safaricom.co.ke.evil.example/",
        "https://api.safaricom.co.ke@evil.example/",
        "gopher://127.0.0.1:6379/_INFO",
        "https:///",
    ],
)
def test_bad_base_urls_are_refused_at_construction(url):
    with pytest.raises(AdapterConfigError):
        http.check_url(url, ALLOW)
    with pytest.raises(AdapterConfigError):
        http.client(url, ALLOW)


def test_loopback_http_is_allowed_for_local_services_only():
    assert http.check_url("http://127.0.0.1:8080/", {"127.0.0.1"})
    with pytest.raises(AdapterConfigError):
        http.check_url("http://127.0.0.1:8080/", ALLOW)


def test_client_never_follows_redirects_or_reads_proxy_env(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://attacker.example:3128")
    c = http.client("https://api.safaricom.co.ke", ALLOW)
    assert c.follow_redirects is False
    assert c.trust_env is False
    assert c.timeout.connect == 2.0 and c.timeout.read == 10.0


async def test_requests_outside_the_allowlist_are_blocked_even_with_absolute_urls():
    calls = []

    async def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://evil.example/steal"})

    c = http.client("https://api.safaricom.co.ke", ALLOW, transport=httpx.MockTransport(handler))
    r = await c.get("/oauth/v1/generate")
    assert r.status_code == 302 and calls == ["https://api.safaricom.co.ke/oauth/v1/generate"]
    with pytest.raises(http.SsrfBlocked):
        await c.get("https://evil.example/steal")
    with pytest.raises(http.SsrfBlocked):
        await c.get("http://169.254.169.254/latest/meta-data/")
    assert len(calls) == 1
    await c.aclose()
