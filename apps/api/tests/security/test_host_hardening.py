"""Host hardening lint for the files bootstrap-droplet.sh installs (security review of 2026-10-23): M1 the sshd
drop-in is read first and its effective values are checked, L3 forwarding and tunnels off; H1 the ruleset replaces
only its own table, admits tailscaled and loads under a dead-man switch; M2 Caddy's admin API on a private socket;
M4 NTP, echo requests and DNS stay inside the egress allowlist; L1 the header block defers explicitly. nft,
dnsmasq and caddy cannot run here, so docs/runbooks/host-hardening-trial.md proves the same on a scratch host."""

import re
from pathlib import Path

import pytest

from rada.adapters.breach.hibp import ALLOW as HIBP
from rada.adapters.geocoder.google import ALLOW as GOOGLE
from rada.adapters.payments.daraja import ALLOW as DARAJA
from rada.adapters.sms.africastalking import ALLOW as AFRICASTALKING

DEPLOY = Path(__file__).resolve().parents[4] / "deploy"
SSHD = (DEPLOY / "sshd-rada.conf").read_text(encoding="utf-8")
BOOTSTRAP = (DEPLOY / "bootstrap-droplet.sh").read_text(encoding="utf-8")
NFT = (DEPLOY / "nftables.conf").read_text(encoding="utf-8")
DNSMASQ = (DEPLOY / "dnsmasq-rada.conf.tmpl").read_text(encoding="utf-8")
DNSMASQ_DEPLOY = (DEPLOY / "dnsmasq-rada-deploy.conf").read_text(encoding="utf-8")
CADDYFILE = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
CADDY_DROP_IN = (DEPLOY / "caddy-rada.conf").read_text(encoding="utf-8")
DIRECTIVES = {k.lower(): v for k, v in (line.split(None, 1) for line in SSHD.splitlines() if line.strip())}
VERIFIED = re.findall(r'"([^"]+)"', re.search(r"for want in (.*?); do", BOOTSTRAP, re.S).group(1))


@pytest.mark.parametrize(
    "key,value",
    [
        ("passwordauthentication", "no"),
        ("kbdinteractiveauthentication", "no"),
        ("permitemptypasswords", "no"),
        ("permitrootlogin", "prohibit-password"),
        ("authenticationmethods", "publickey"),
        ("allowtcpforwarding", "no"),
        ("allowstreamlocalforwarding", "no"),
        ("allowagentforwarding", "no"),
        ("x11forwarding", "no"),
        ("permittunnel", "no"),
    ],
)
def test_sshd_setting(key, value):
    assert DIRECTIVES.get(key) == value


def test_bootstrap_verifies_every_security_setting_after_install():
    keys = {w.split(" ", 1)[0] for w in VERIFIED}
    assert {
        "port",
        "passwordauthentication",
        "kbdinteractiveauthentication",
        "permitrootlogin",
        "authenticationmethods",
        "allowtcpforwarding",
        "allowstreamlocalforwarding",
        "allowagentforwarding",
        "x11forwarding",
        "permittunnel",
    } <= keys


@pytest.mark.parametrize("want", [w for w in VERIFIED if not w.startswith("port ")])
def test_each_verified_value_is_the_one_the_file_sets(want):
    key, pattern = want.split(" ", 1)
    assert re.fullmatch(pattern, DIRECTIVES[key].lower()), want


def test_the_drop_in_is_read_before_any_other():
    assert "> /etc/ssh/sshd_config.d/00-rada.conf" in BOOTSTRAP
    assert "rm -f /etc/ssh/sshd_config.d/90-rada.conf" in BOOTSTRAP
    assert BOOTSTRAP.index('SSHD_EFFECTIVE="$(sshd -T)"') < BOOTSTRAP.index("systemctl reload ssh")


def test_the_full_profile_refuses_a_host_on_the_tailnet_before_changing_anything_unless_it_is_a_trial():
    guard = BOOTSTRAP.index("systemctl is-active --quiet tailscaled")
    assert guard < BOOTSTRAP.index('log "base packages"')
    assert '[ "${RADA_TAILSCALE_FIREWALL_TRIAL:-0}" = 1 ]' in BOOTSTRAP[guard : guard + 400]
    assert "RADA_BOOTSTRAP_PROFILE=minimal" in BOOTSTRAP[guard : guard + 600]


def test_the_time_daemons_user_is_found_before_changing_anything():
    assert BOOTSTRAP.index('[ -n "$NTP_USER" ] || die') < BOOTSTRAP.index('log "base packages"')


def chain(name: str) -> str:
    return re.search(r"chain " + name + r" \{(.*?)\n\t\}", NFT, re.S).group(1)


def test_the_ruleset_replaces_only_its_own_table():
    assert "flush ruleset" not in NFT
    body = [line for line in NFT.splitlines() if line.strip() and not line.startswith("#")]
    assert body[:3] == ["table inet rada", "delete table inet rada", "table inet rada {"]


def test_tailscaled_is_admitted_by_its_bypass_mark_and_its_direct_path():
    assert "meta mark & 0x00ff0000 == 0x00080000 accept" in chain("output")
    assert "udp dport 41641 accept" in chain("input")


def test_ntp_leaves_only_from_the_time_daemon():
    output = chain("output")
    assert 'meta skuid "__NTP_USER__" udp dport 123 accept' in output
    assert not re.search(r"^\s*udp dport 123 accept", output, re.M)


def test_only_root_may_send_echo_requests():
    output = chain("output")
    for drop, accept in (
        ("icmp type echo-request meta skuid != 0 drop", "ip protocol icmp accept"),
        ("icmpv6 type echo-request meta skuid != 0 drop", "ip6 nexthdr ipv6-icmp accept"),
    ):
        assert output.index(drop) < output.index(accept)


def render_command(target: str) -> str:
    end = BOOTSTRAP.index(f"> {target}")
    return BOOTSTRAP[BOOTSTRAP.rindex("\nsed ", 0, end) : end]


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (NFT, "/etc/nftables.conf"),
        (DNSMASQ, "/etc/dnsmasq.d/rada.conf"),
        (DNSMASQ_DEPLOY, "/etc/rada/dnsmasq-deploy.conf"),
    ],
)
def test_bootstrap_renders_every_placeholder(source, target):
    placeholders = set(re.findall(r"__[A-Z0-9_]+__", source))
    assert placeholders
    assert placeholders <= set(re.findall(r"s/(__[A-Z0-9_]+__)/", render_command(target)))


def test_the_firewall_loads_last_through_the_dead_man_switch():
    assert "nft -f /etc/nftables.conf" not in BOOTSTRAP
    assert "enable --quiet nftables" not in BOOTSTRAP
    apply = BOOTSTRAP.index("rada-firewall apply")
    assert apply > BOOTSTRAP.index("systemctl restart caddy")
    assert apply < BOOTSTRAP.index("cat <<CHECKLIST\n\nBootstrap complete.")
    assert "rada-firewall confirm" in BOOTSTRAP[apply:]


def test_dnsmasq_never_pulls_in_an_unconfirmed_ruleset_at_boot():
    drop_in = re.search(r"printf '(\[Unit\][^']*)' > /etc/systemd/system/dnsmasq.service.d/rada.conf", BOOTSTRAP)
    assert "Requires=" not in drop_in.group(1) and "Wants=" not in drop_in.group(1)
    assert "After=nftables.service" in drop_in.group(1)


def domains(text: str, pattern: str) -> set[str]:
    return {name for line in re.findall(pattern, text, re.M) for name in line.split("/")}


@pytest.mark.parametrize("text", [DNSMASQ, DNSMASQ_DEPLOY], ids=["core", "deploy"])
def test_every_allowlisted_name_is_resolved_through_both_upstreams(text):
    names = domains(text, r"^nftset=/(.*)/[46]#")
    assert names
    assert names <= domains(text, r"^server=/(.*)/__DNS1__$")
    assert names <= domains(text, r"^server=/(.*)/__DNS2__$")


def test_dnsmasq_answers_nxdomain_for_every_other_name():
    assert re.search(r"^address=/#/$", DNSMASQ, re.M)
    assert not re.search(r"^server=[^/]", DNSMASQ, re.M)
    assert not re.search(r"^server=/#/", DNSMASQ, re.M)
    assert "conf-file=" not in DNSMASQ


def test_the_deploy_names_are_never_in_the_core_resolver():
    deploy = domains(DNSMASQ_DEPLOY, r"^nftset=/(.*)/[46]#")
    core = domains(DNSMASQ, r"^(?:server|nftset)=/(.*?)/(?:__DNS[12]__|[46]#)")
    assert deploy and core and not deploy & core


def test_every_host_an_adapter_may_call_resolves_through_the_firewall():
    core = domains(DNSMASQ, r"^nftset=/(.*)/[46]#")
    assert core >= HIBP | DARAJA | AFRICASTALKING
    assert "__GEOCODER_HOST__" in core
    assert all(f'GEOCODER_HOST="{host}"' in BOOTSTRAP for host in GOOGLE)
    assert 'if [ "${RADA_GEOCODER:-}" = google ]' in BOOTSTRAP


def test_caddy_admin_api_is_a_socket_only_caddy_can_reach():
    global_options = CADDYFILE[: CADDYFILE.index("\n}\n")]
    assert re.search(r"^\s*admin unix//run/caddy/admin\.sock$", global_options, re.M)
    assert "RuntimeDirectory=caddy" in CADDY_DROP_IN and "RuntimeDirectoryMode=0750" in CADDY_DROP_IN
    assert BOOTSTRAP.index("/etc/systemd/system/caddy.service.d/rada.conf") < BOOTSTRAP.index("systemctl restart caddy")


def test_the_header_block_defers_explicitly():
    block = re.search(r"\theader \{\n(.*?)\n\t\}", CADDYFILE, re.S).group(1)
    assert block.splitlines()[0].strip() == "defer"
