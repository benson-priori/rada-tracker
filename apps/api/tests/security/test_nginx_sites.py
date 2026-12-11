"""Edge configuration lint for deploy/nginx, the shared droplet's front for Rada (the user's decision, 2026-10-30:
the existing nginx, not Caddy). It holds nginx to the policy test_caddy_headers.py holds the Caddyfile to, and pins
that nothing Rada adds changes the other application's sites. The API site is live now; the web sites wait in
rada-web.conf while the web apps run on MochaHost."""

import re
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[4] / "deploy"
API = (DEPLOY / "nginx" / "rada-api.conf").read_text(encoding="utf-8")
WEB = (DEPLOY / "nginx" / "rada-web.conf").read_text(encoding="utf-8")
HTTP = (DEPLOY / "nginx" / "rada-http.conf").read_text(encoding="utf-8")
LOG = (DEPLOY / "nginx" / "rada-00-log.conf").read_text(encoding="utf-8")
SCRIPT = (DEPLOY / "nginx-rada.sh").read_text(encoding="utf-8")
DEPLOY_SH = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
SITES = {"api.radatrack.veripay.ke": 8000, "radatrack.veripay.ke": 3000, "office.radatrack.veripay.ke": 3001}
UNITS = {"radatrack.veripay.ke": "rada-web-owner", "office.radatrack.veripay.ke": "rada-web-office"}
GROUPS = {
    "api": (API, ["api.radatrack.veripay.ke"]),
    "web": (WEB, ["radatrack.veripay.ke", "office.radatrack.veripay.ke"]),
}
SIGNED_IP = ("X-Rada-Client-IP", "X-Rada-Client-Sig")


def blocks(text: str) -> dict[str, str]:
    found = {}
    for part in re.split(r"(?m)^server \{$", text)[1:]:
        name = re.search(r"server_name ([^;]+);", part)
        assert name, part[:80]
        found[name.group(1)] = part
    return found


SERVERS = blocks(API) | blocks(WEB)


def test_each_site_proxies_to_its_loopback_process():
    assert set(blocks(API)) == {"api.radatrack.veripay.ke"}
    assert set(blocks(WEB)) == set(UNITS)
    for name, port in SITES.items():
        assert f"proxy_pass http://127.0.0.1:{port};" in SERVERS[name], name


@pytest.mark.parametrize("name", sorted(SITES))
def test_the_client_address_reaches_rada_only_as_set_here(name):
    site = SERVERS[name]
    assert "proxy_set_header X-Real-IP $remote_addr;" in site
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in site
    assert 'proxy_set_header Forwarded "";' in site
    assert 'proxy_set_header X-Rada-Country "";' in site
    assert "server_tokens off;" in site
    assert re.search(r'add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;', site)


def test_the_api_site_passes_the_signed_client_ip_untouched():
    """The web apps on MochaHost reach the API from a shared address, so the API takes the browser's address from
    X-Rada-Client-IP, and only when X-Rada-Client-Sig verifies. nginx forwards request headers by default; nothing
    here may set, clear or stop them."""
    api = SERVERS["api.radatrack.veripay.ke"]
    for header in SIGNED_IP:
        assert not re.search(rf"(?i)proxy_set_header\s+{header}\s", api), header
    assert "proxy_pass_request_headers" not in api
    assert "underscores_in_headers" not in api and "ignore_invalid_headers" not in api


@pytest.mark.parametrize("name", sorted(UNITS))
def test_the_web_sites_drop_a_browser_sent_signed_client_ip(name):
    for header in SIGNED_IP:
        assert f'proxy_set_header {header} "";' in SERVERS[name], header


def test_the_api_site_keeps_the_caddyfile_header_policy():
    api = SERVERS["api.radatrack.veripay.ke"]
    for header in (
        "X-Content-Type-Options nosniff",
        "X-Frame-Options DENY",
        "Referrer-Policy no-referrer",
        "Content-Security-Policy \"default-src 'none'; frame-ancestors 'none'\"",
        'Cache-Control "no-store"',
    ):
        assert f"add_header {header} always;" in api, header
        assert f"proxy_hide_header {header.split()[0]};" in api, header
    assert "client_max_body_size 256k;" in api
    assert "proxy_read_timeout 10s;" in api and "proxy_connect_timeout 2s;" in api


@pytest.mark.parametrize("path", ["/metrics", "/metrics/x", "/readyz", "/docs", "/redoc", "/openapi.json"])
def test_internal_paths_are_hidden_on_the_api_site(path):
    pattern = re.search(r"location ~ (\S+) \{\s*return 404;", SERVERS["api.radatrack.veripay.ke"])
    assert pattern
    assert re.match(pattern.group(1), path)


@pytest.mark.parametrize("path", ["/fleet/zones", "/auth/otp/start", "/docsx", "/openapi.jsonx"])
def test_public_paths_are_proxied(path):
    pattern = re.search(r"location ~ (\S+) \{", SERVERS["api.radatrack.veripay.ke"])
    assert pattern
    assert not re.match(pattern.group(1), path)


@pytest.mark.parametrize("name", sorted(UNITS))
def test_the_web_sites_leave_the_nonce_csp_to_the_app(name):
    assert "Content-Security-Policy" not in SERVERS[name]


def test_listen_lines_carry_only_the_options_every_site_on_the_shared_port_carries():
    for text in (HTTP, API, WEB):
        for line in re.findall(r"(?m)^\s*listen ([^;]+);", text):
            assert line in ("80", "[::]:80", "443 ssl http2", "[::]:443 ssl http2"), line
    for text in (API, WEB):
        assert "listen 443 ssl http2;" in text and "listen [::]:443 ssl http2;" in text


def test_the_log_keeps_no_query_string():
    assert "$uri" in LOG
    assert "$request_uri" not in LOG and "$args" not in LOG and "$query_string" not in LOG


def test_every_log_format_is_defined_once_in_a_file_nginx_includes_before_the_sites_that_use_it():
    """nginx includes conf.d/*.conf in name order and resolves a format at the access_log line naming it: on the
    droplet, rada-api.conf sorted before the rada-http.conf that defined rada_json, and `nginx -t` refused it."""
    defined: set[str] = set()
    for path in sorted((DEPLOY / "nginx").glob("*.conf"), key=lambda p: p.name):
        text = path.read_text(encoding="utf-8")
        for used in re.findall(r"(?m)^\s*access_log \S+ (\w+)", text):
            assert used in defined, f"{path.name} logs with {used} before any file defines it"
        for name in re.findall(r"(?m)^log_format (\w+)", text):
            assert name not in defined, f"{name} is defined twice"
            defined.add(name)
    assert defined == {"rada_json"}


def test_the_log_format_goes_in_with_the_port_80_site_before_any_https_site():
    assert SCRIPT.index("apply rada-00-log.conf rada-http.conf") < SCRIPT.index('apply "rada-$group.conf"')


@pytest.mark.parametrize("group", sorted(GROUPS))
def test_each_group_s_certificate_covers_exactly_its_sites(group):
    """The certificate is named after the group's first domain. The api group asks for api.radatrack alone, because
    the HTTP-01 challenge for radatrack and office reaches MochaHost, not this droplet, while the web apps run there."""
    conf, names = GROUPS[group]
    domains = re.search(rf"{group.upper()}_DOMAINS=\(([^)]+)\)", SCRIPT)
    assert domains and domains.group(1).split() == names
    assert set(blocks(conf)) == set(names)
    live = f"/etc/letsencrypt/live/{names[0]}/"
    assert conf.count(f"ssl_certificate {live}fullchain.pem;") == len(names)
    assert conf.count(f"ssl_certificate_key {live}privkey.pem;") == len(names)
    assert 'local cert="${domains[0]}"' in SCRIPT and '--cert-name "$cert"' in SCRIPT


def test_the_default_install_is_the_api_alone():
    assert 'install) do_install "${2:-api}" ;;' in SCRIPT
    assert 'apply "rada-$group.conf"' in SCRIPT
    remove = SCRIPT[SCRIPT.index("do_remove() {") :]
    for name in ("rada-api.conf", "rada-web.conf", "rada-http.conf", "rada-00-log.conf"):
        assert f'"$CONF_DIR/{name}"' in remove.split("\n", 2)[1], name


def test_the_challenge_site_answers_every_name():
    challenge = re.search(r"server_name ([^;]+);", HTTP)
    assert challenge and set(challenge.group(1).split()) == set(SITES)


@pytest.mark.parametrize("name", sorted(UNITS))
def test_the_unit_and_the_deploy_gate_use_the_sites_port(name):
    unit, port = UNITS[name], SITES[name]
    service = (DEPLOY / "systemd" / f"{unit}.service").read_text(encoding="utf-8")
    assert f"Environment=PORT={port}\n" in service
    assert "Environment=HOSTNAME=127.0.0.1\n" in service
    assert f"EnvironmentFile=/etc/rada/web-{unit.removeprefix('rada-web-')}.env\n" in service
    assert "EnvironmentFile=/etc/rada/env\n" not in service, "a web unit never reads the API's secrets"
    assert f"{unit}) curl -fsS --max-time 3 http://127.0.0.1:{port}/api/health/ready" in DEPLOY_SH


def test_the_owner_csp_reads_the_one_map_style_the_api_hands_out():
    """RADA_MAP_STYLE_URL is set once, in /etc/rada/env. deploy.sh copies it into web-shared.env on every switch, and
    that file comes after the app's own, so the style the API serves and the tile host the CSP allows cannot drift."""
    service = (DEPLOY / "systemd" / "rada-web-owner.service").read_text(encoding="utf-8")
    own = service.index("EnvironmentFile=/etc/rada/web-owner.env\n")
    assert own < service.index("EnvironmentFile=/etc/rada/web-shared.env\n")
    switch = DEPLOY_SH[DEPLOY_SH.index("switch_to() {") :]
    assert switch.index("write_web_shared") < switch.index("systemctl daemon-reload")
    assert "RADA_MAP_STYLE_URL=%s" in DEPLOY_SH
