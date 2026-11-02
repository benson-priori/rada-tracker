"""A visitor cannot choose the address the web apps sign or the API trusts (security's M1 on the signed client IP).

The web apps read the client address from X-Real-IP (`RADA_CLIENT_IP_SOURCE=x-real-ip`) and sign it into
X-Rada-Client-IP for the API, so nginx must set that header from the connecting address and drop any copy a
visitor sends. The droplet's /etc/nginx/conf.d files were byte-identical to these on 2026-11-02.
"""

import re

import pytest

from tests.ops.conftest import REPO
from tests.ops.nginx_conf import NGINX, parse, servers, walk

SYSTEMD = REPO / "deploy" / "systemd"
TRUSTED_PEER_DIRECTIVES = {"real_ip_header", "set_real_ip_from", "real_ip_recursive"}
WEB_UNITS = {"rada-web-owner.service": "3000", "rada-web-office.service": "3001"}


def proxied_locations(server):
    for words, children in server:
        if words and words[0] == "location" and any(w[0] == "proxy_pass" for w, _ in children):
            yield children


def headers(location):
    return {w[1].lower(): (w[2] if len(w) > 2 else "") for w, _ in location if w[0] == "proxy_set_header"}


def proxy_pass(location):
    return next(w[1] for w, _ in location if w[0] == "proxy_pass")


@pytest.mark.parametrize("name", sorted(p.name for p in NGINX.glob("*.conf")))
def test_no_site_trusts_a_forwarded_address_or_underscored_header(name):
    for words, _ in walk(parse(NGINX / name)):
        assert words[0] not in TRUSTED_PEER_DIRECTIVES, f"{name}: {' '.join(words)} lets a header set $remote_addr"
        assert words[:2] != ["underscores_in_headers", "on"], f"{name}: X_Real_IP would reach the app"


@pytest.mark.parametrize("name", ["rada-web.conf", "rada-api.conf"])
def test_every_proxied_location_sets_the_address_from_the_connection(name):
    locations = [loc for server in servers(name) for loc in proxied_locations(server)]
    assert locations
    for location in locations:
        sent = headers(location)
        assert sent["x-real-ip"] == "$remote_addr"
        assert sent["x-forwarded-for"] == "$remote_addr"
        assert sent["forwarded"] == ""
        assert sent["x-rada-country"] == ""
        assert re.fullmatch(r"http://127\.0\.0\.1:\d+", proxy_pass(location))


def test_the_web_sites_drop_a_visitors_own_signed_address():
    locations = [loc for server in servers("rada-web.conf") for loc in proxied_locations(server)]
    assert len(locations) == 2
    for location in locations:
        sent = headers(location)
        assert sent["x-rada-client-ip"] == ""
        assert sent["x-rada-client-sig"] == ""


def test_the_api_site_passes_the_signed_address_through_for_the_api_to_verify():
    for server in servers("rada-api.conf"):
        for location in proxied_locations(server):
            assert not {"x-rada-client-ip", "x-rada-client-sig"} & headers(location).keys()


def test_the_web_units_listen_only_where_nginx_proxies():
    ports = {proxy_pass(loc).rsplit(":", 1)[1] for s in servers("rada-web.conf") for loc in proxied_locations(s)}
    assert ports == set(WEB_UNITS.values())
    for unit, port in WEB_UNITS.items():
        text = (SYSTEMD / unit).read_text(encoding="utf-8")
        assert "Environment=HOSTNAME=127.0.0.1" in text.splitlines()
        assert f"Environment=PORT={port}" in text.splitlines()
