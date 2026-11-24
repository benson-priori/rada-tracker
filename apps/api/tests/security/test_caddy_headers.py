"""Edge configuration lint for deploy/Caddyfile. Enforces REVIEW R2.3 and threat-model section 4 (recon)."""

import re
from pathlib import Path

import pytest

CADDYFILE = Path(__file__).resolve().parents[4] / "deploy" / "Caddyfile"
TEXT = CADDYFILE.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "header,value",
    [
        ("Strict-Transport-Security", "max-age=31536000"),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        ("Referrer-Policy", "no-referrer"),
        ("Content-Security-Policy", "default-src 'none'"),
        ("Cache-Control", "no-store"),
    ],
)
def test_security_header_set(header, value):
    assert re.search(rf"^\s*{re.escape(header)}\s+\"?{re.escape(value)}", TEXT, re.M), header


def test_server_header_removed():
    assert re.search(r"^\s*-Server\s*$", TEXT, re.M)


@pytest.mark.parametrize("path", ["/metrics", "/metrics/*", "/readyz", "/docs", "/redoc", "/openapi.json"])
def test_internal_paths_hidden(path):
    m = re.search(r"@internal path (.+)$", TEXT, re.M)
    assert m and path in m.group(1).split()
    assert re.search(r"respond @internal 404", TEXT)


def test_body_cap_matches_api_setting():
    assert re.search(r"request_body\s*\{\s*max_size 256KB", TEXT)


def test_client_ip_headers_are_overwritten_by_caddy_only():
    assert re.search(r"header_up X-Real-IP \{remote_host\}", TEXT)
    assert re.search(r"header_up X-Forwarded-For \{remote_host\}", TEXT)
    assert re.search(r"header_up -Forwarded", TEXT)
    assert re.search(r"header_up -X-Rada-Country", TEXT)


def test_upstream_is_loopback_with_timeouts():
    assert re.search(r"reverse_proxy 127\.0\.0\.1:\d+", TEXT)
    assert re.search(r"read_timeout 10s", TEXT) and re.search(r"dial_timeout 2s", TEXT)


def test_no_plaintext_site_block():
    assert not re.search(r"^http://", TEXT, re.M)
    assert "api.radatrack.veripay.ke {" in TEXT
