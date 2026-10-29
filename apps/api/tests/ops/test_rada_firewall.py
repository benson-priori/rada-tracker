import os
import subprocess

import pytest

from tests.ops.conftest import REPO

FIREWALL = REPO / "deploy" / "rada-firewall"
UNIT = "rada-firewall-revert"
STUBS = """set -euo pipefail
calls="$2"
id() { echo 0; }
nft() {
  echo "nft $*" >> "$calls"
  [ "$*" != "-f /etc/nftables.conf" ] || [ "${NFT_LOAD_FAILS:-0}" = 0 ]
}
systemctl() {
  echo "systemctl $*" >> "$calls"
  case "$*" in
    "is-active --quiet rada-firewall-revert.timer") [ "${ARMED:-1}" = 1 ] ;;
    "is-active --quiet tailscaled") [ "${TAILSCALED:-0}" = 1 ] ;;
  esac
}
systemd-run() { echo "systemd-run $*" >> "$calls"; }
eval "$(sed -n '/^CONF=/p;/^UNIT=/p;/^GRACE=/p;/^die()/p;/^session_client()/p' "$1")"
eval "$(sed -n '/^on_tailnet() {/,/^}/p;/^apply() {/,/^}/p;/^confirm() {/,/^}/p' "$1")"
"$3"
"""
APPLIED = [
    "nft -c -f /etc/nftables.conf",
    f"systemctl stop {UNIT}.timer",
    f"systemctl reset-failed {UNIT}.timer {UNIT}.service",
    f"systemd-run --quiet --unit={UNIT} --on-active=180 --timer-property=AccuracySec=1s "
    "/usr/sbin/nft delete table inet rada",
    "nft -f /etc/nftables.conf",
    "systemctl try-restart dnsmasq",
]


def run(bash: str, tmp_path, action: str, **env: str) -> tuple[subprocess.CompletedProcess, list[str]]:
    calls = tmp_path / "calls"
    base = {k: v for k, v in os.environ.items() if not k.startswith("SSH_")}
    r = subprocess.run(
        [bash, "-c", STUBS, "firewall", FIREWALL.as_posix(), calls.as_posix(), action],
        env=base | env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return r, calls.read_text().splitlines() if calls.exists() else []


@pytest.mark.parametrize(
    ("client", "tailnet"),
    [
        ("100.64.0.1", True),
        ("100.101.102.103", True),
        ("100.127.255.254", True),
        ("100.63.255.255", False),
        ("100.128.0.1", False),
        ("100.x.0.1", False),
        ("41.90.1.2", False),
        ("fd7a:115c:a1e0::1", True),
        ("fd7a:115c:a1e1::1", False),
        ("", False),
    ],
)
def test_on_tailnet_knows_the_tailscale_ranges(bash, client, tailnet):
    script = 'eval "$(sed -n \'/^on_tailnet() {/,/^}/p\' "$1")"; if on_tailnet "$2"; then echo yes; else echo no; fi'
    r = subprocess.run([bash, "-c", script, "t", FIREWALL.as_posix(), client], capture_output=True, text=True)
    assert r.stdout.strip() == ("yes" if tailnet else "no"), r.stderr


def test_apply_arms_the_revert_before_it_loads_and_refills_the_sets_after(bash, tmp_path):
    r, calls = run(bash, tmp_path, "apply")
    assert r.returncode == 0, r.stderr
    assert calls == APPLIED
    assert "rada-firewall confirm" in r.stdout


def test_a_failed_load_disarms_the_revert_so_the_previous_rules_stay(bash, tmp_path):
    r, calls = run(bash, tmp_path, "apply", NFT_LOAD_FAILS="1")
    assert r.returncode != 0 and "the previous rules stay" in r.stderr
    assert calls == [*APPLIED[:5], f"systemctl stop {UNIT}.timer"]


def test_confirm_on_a_tailnet_host_must_come_over_the_tailnet(bash, tmp_path):
    r, calls = run(bash, tmp_path, "confirm", TAILSCALED="1", SSH_CONNECTION="41.90.1.2 51234 10.0.0.5 22")
    assert r.returncode != 0 and "over the tailnet" in r.stderr
    assert "systemctl enable --quiet nftables" not in calls and f"systemctl stop {UNIT}.timer" not in calls


@pytest.mark.parametrize(
    "env",
    [
        {"TAILSCALED": "1", "SSH_CONNECTION": "100.101.102.103 51234 100.64.0.9 22"},
        {"TAILSCALED": "1", "SSH_CLIENT": "100.101.102.103 51234 22"},
        {"TAILSCALED": "0", "SSH_CONNECTION": "41.90.1.2 51234 10.0.0.5 22"},
    ],
    ids=["tailnet", "tailscale-ssh", "no-tailscaled"],
)
def test_confirm_disarms_the_revert_and_loads_the_rules_at_boot(bash, tmp_path, env):
    r, calls = run(bash, tmp_path, "confirm", **env)
    assert r.returncode == 0, r.stderr
    assert calls[-2:] == [f"systemctl stop {UNIT}.timer", "systemctl enable --quiet nftables"]


def test_confirm_with_nothing_armed_changes_nothing(bash, tmp_path):
    r, calls = run(bash, tmp_path, "confirm", ARMED="0")
    assert r.returncode != 0 and "nothing to confirm" in r.stderr
    assert calls == [f"systemctl is-active --quiet {UNIT}.timer"]
