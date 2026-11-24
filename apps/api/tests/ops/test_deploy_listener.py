"""deploy.sh's port 5027 guards: which unit must hold the port, who holds it, and the checks a deploy makes before it
changes anything. Each function is taken from deploy.sh and run with its system commands stubbed."""

import os
import subprocess

import pytest

from tests.ops.conftest import REPO

DEPLOY_SH = REPO / "deploy" / "deploy.sh"
STUBS = """set -euo pipefail
calls="$2"
: > "$calls"
log() { echo "log $*" >> "$calls"; }
die() { echo "refused: $*"; exit 1; }
UNITS="${T_UNITS-}"
LEGACY_UNIT="${T_LEGACY-}"
TIMERS="${T_TIMERS-}"
UNIT_USER=rada
ss() {
  echo "ss $*" >> "$calls"
  [ -z "${T_PID-}" ] || printf 'LISTEN 0 4096 0.0.0.0:5027 0.0.0.0:* users:(("radactl",pid=%s,fd=8))\\n' "$T_PID"
  [ -z "${T_PID-}" ] || printf 'LISTEN 0 4096 [::]:5027 [::]:* users:(("radactl",pid=999,fd=9))\\n'
}
ps() {
  [ "$*" = "-o unit= -p ${T_PID-}" ] && [ -n "${T_UNIT-}" ] || return 1
  printf '%s\\n' "$T_UNIT"
}
systemctl() {
  echo "systemctl $*" >> "$calls"
  case "$1" in
    is-enabled|is-active) [ "${T_LEGACY_ON-1}" = 1 ] ;;
  esac
}
unit_exists() { [ "$1" = fmb-listener ]; }
ops_port() { :; }
runuser() {
  echo "runuser $*" >> "$calls"
  [ "$1 $2 $3" = "-u rada --" ] || return 2
  shift 3
  case "$1" in
    test) [ "${T_DENY-}" != test ] ;;
    find)
      echo "find from $PWD" >> "$calls"
      if [ "${T_DENY-}" = find ]; then
        echo "$2/locked/only-owner.js"
        echo "find: '$2/locked': Permission denied" >&2
        return 1
      fi ;;
  esac
}
eval "${T_EXTRA-}"
for f in $(printf '%s\\n' "$3" ${T_HELPERS-listener_unit holds_5027 port_5027_holder} | sort -u); do
  eval "$(sed -n "/^$f() {/,/^}/p" "$1")"
done
shift 3
"$@"
"""


def run(bash: str, tmp_path, *call: str, **env: str) -> tuple[subprocess.CompletedProcess, list[str]]:
    """Runs `call` after deploy.sh's function `call[0]` (and the listener helpers) is evaluated over the stubs."""
    calls = tmp_path / "calls"
    stubbed = {f"T_{k.upper()}": v for k, v in env.items()}
    r = subprocess.run(
        [bash, "-c", STUBS, "guards", DEPLOY_SH.as_posix(), calls.as_posix(), call[0], *call],
        env={**os.environ, **stubbed},
        capture_output=True,
        text=True,
        timeout=30,
    )
    return r, calls.read_text().splitlines() if calls.exists() else []


POST_SWAP = "rada-listener rada-api rada-worker rada-web-owner rada-web-office"
APPS_ONLY = "rada-api rada-worker rada-web-owner rada-web-office"


@pytest.mark.parametrize(
    ("units", "legacy", "expected"),
    [
        (POST_SWAP, "fmb-listener", "rada-listener"),
        ("rada-listener", "", "rada-listener"),
        (APPS_ONLY, "fmb-listener", "fmb-listener"),
        (APPS_ONLY, "fmb-listener.service", "fmb-listener"),
        ("rada-listener-canary rada-api", "fmb-listener", "fmb-listener"),
        (APPS_ONLY, "", ""),
    ],
    ids=["post-swap", "no-legacy", "apps-only", "legacy-with-suffix", "word-match", "none"],
)
def test_the_unit_that_must_hold_5027_comes_from_the_config(bash, tmp_path, units, legacy, expected):
    r, _ = run(bash, tmp_path, "listener_unit", units=units, legacy=legacy)
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"{expected}\n"


@pytest.mark.parametrize(
    ("pid", "unit", "holder"),
    [
        ("1274487", "rada-listener.service", "rada-listener"),
        ("3582268", "fmb-listener.service", "fmb-listener"),
        ("4100", "session-3.scope", "session-3.scope"),
        ("4100", "", ""),
        ("", "", ""),
    ],
    ids=["rada-listener", "legacy", "not-a-service", "process-gone", "free"],
)
def test_the_holder_of_5027_is_the_unit_of_the_first_process_listening_on_it(bash, tmp_path, pid, unit, holder):
    r, calls = run(bash, tmp_path, "port_5027_holder", pid=pid, unit=unit)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == holder
    assert calls == ["ss -tlnpH sport = :5027"]


def test_an_apps_only_deploy_never_stops_the_legacy_listener(bash, tmp_path):
    r, calls = run(bash, tmp_path, "stop_legacy", units=APPS_ONLY, legacy="fmb-listener")
    assert r.returncode == 0, r.stderr
    assert calls == ["log leaving fmb-listener on port 5027: rada-listener is not in RADA_UNITS"]


@pytest.mark.parametrize(("on", "stopped"), [("1", True), ("0", False)], ids=["running", "already-off"])
def test_a_deploy_with_rada_listener_stops_the_legacy_listener_only_while_it_runs(bash, tmp_path, on, stopped):
    r, calls = run(bash, tmp_path, "stop_legacy", units=POST_SWAP, legacy="fmb-listener", legacy_on=on)
    assert r.returncode == 0, r.stderr
    assert ("systemctl disable --now --quiet fmb-listener" in calls) is stopped


@pytest.mark.parametrize(
    ("unit", "ready"),
    [("rada-listener.service", True), ("fmb-listener.service", False), ("stray.service", False), ("", False)],
    ids=["own-process", "legacy-lingers", "stray", "free"],
)
def test_rada_listener_is_ready_only_when_its_own_process_holds_5027(bash, tmp_path, unit, ready):
    r, _ = run(bash, tmp_path, "ready_once", "rada-listener", pid="4001" if unit else "", unit=unit)
    assert (r.returncode == 0) is ready, r.stdout + r.stderr


@pytest.mark.parametrize(
    ("units", "legacy", "unit", "refusal"),
    [
        (POST_SWAP, "fmb-listener", "", None),
        (APPS_ONLY, "fmb-listener", "fmb-listener.service", None),
        (
            APPS_ONLY,
            "fmb-listener",
            "",
            "refused: RADA_UNITS has no rada-listener, so fmb-listener must keep port 5027, but it is held by nothing;"
            " start fmb-listener first",
        ),
        (
            APPS_ONLY,
            "fmb-listener",
            "stray.service",
            "refused: RADA_UNITS has no rada-listener, so fmb-listener must keep port 5027, but it is held by stray;"
            " start fmb-listener first",
        ),
        (
            APPS_ONLY,
            "",
            "",
            "refused: nothing would serve port 5027: put rada-listener in RADA_UNITS, or name the listener that keeps"
            " serving it in RADA_LEGACY_UNIT",
        ),
    ],
    ids=["with-rada-listener", "apps-only-legacy-holds", "apps-only-legacy-down", "apps-only-stray", "no-listener"],
)
def test_a_deploy_refuses_a_config_that_leaves_5027_unserved(bash, tmp_path, units, legacy, unit, refusal):
    r, _ = run(bash, tmp_path, "check_listener", units=units, legacy=legacy, pid="4002" if unit else "", unit=unit)
    if refusal is None:
        assert r.returncode == 0, r.stdout + r.stderr
    else:
        assert r.returncode == 1 and r.stdout.strip() == refusal


def test_the_unit_user_can_run_the_release_python_and_read_its_web_tree(bash, tmp_path):
    (tmp_path / "rel" / "web").mkdir(parents=True)
    target = (tmp_path / "rel").as_posix()
    r, calls = run(bash, tmp_path, "check_unit_access", target)
    assert r.returncode == 0, r.stdout + r.stderr
    assert calls == [
        f"runuser -u rada -- test -x {target}/.venv/bin/python",
        f"runuser -u rada -- find {target}/web ( -type d ! -executable -o ! -readable ) -print",
        "find from /",
    ]


def test_a_release_without_web_checks_only_the_python(bash, tmp_path):
    (tmp_path / "rel").mkdir()
    r, calls = run(bash, tmp_path, "check_unit_access", (tmp_path / "rel").as_posix())
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(calls) == 1 and " test -x " in calls[0]


def test_a_python_the_unit_user_cannot_run_stops_the_deploy(bash, tmp_path):
    (tmp_path / "rel" / "web").mkdir(parents=True)
    target = (tmp_path / "rel").as_posix()
    r, _ = run(bash, tmp_path, "check_unit_access", target, deny="test")
    assert r.returncode == 1
    assert r.stdout.strip() == f"refused: user rada cannot run {target}/.venv/bin/python, so no unit would start"


def test_a_web_file_the_unit_user_cannot_read_stops_the_deploy_naming_it(bash, tmp_path):
    """find exits 1 on a directory it cannot enter; the refusal must still name the paths, not die on errexit."""
    (tmp_path / "rel" / "web").mkdir(parents=True)
    target = (tmp_path / "rel").as_posix()
    r, _ = run(bash, tmp_path, "check_unit_access", target, deny="find")
    assert r.returncode == 1
    assert r.stdout.startswith(f"refused: user rada cannot read under {target}/web: {target}/web/locked/only-owner.js")
    assert f"find: '{target}/web/locked': Permission denied" in r.stdout


HOLDER = "port_5027_holder() { printf '%s\\n' \"${T_HOLDER-}\"; }"
SWITCH = f"CURRENT=/x; SYSTEMD_DIR=/s; ln() {{ :; }}; install() {{ :; }}; ls() {{ return 1; }}; {HOLDER}"
SWITCH += "; write_web_shared() { :; }; stop_legacy() { :; }; wait_ready() { :; }"
HEALTH = f"CURRENT=/x; PREVIOUS=/y; ready_once() {{ :; }}; {HOLDER}"


def switch(bash: str, tmp_path, **env: str) -> tuple[subprocess.CompletedProcess, list[str]]:
    return run(bash, tmp_path, "switch_to", "/rel", extra=SWITCH, helpers="listener_unit", **env)


def test_a_switch_that_leaves_5027_with_the_wrong_unit_fails_so_the_deploy_falls_back(bash, tmp_path):
    r, calls = switch(bash, tmp_path, units=APPS_ONLY, legacy="fmb-listener", holder="", timers="rada-backup.timer")
    assert r.returncode == 1
    assert calls[-1] == "log port 5027 is held by nothing, not fmb-listener"
    assert not any("rada-backup.timer" in c for c in calls)


def test_a_switch_that_leaves_5027_with_the_expected_unit_goes_on_to_the_timers(bash, tmp_path):
    r, calls = switch(bash, tmp_path, units=APPS_ONLY, legacy="fmb-listener", holder="fmb-listener", timers="t.timer")
    assert r.returncode == 0, r.stdout + r.stderr
    assert calls[-1] == "systemctl enable --quiet --now t.timer"


@pytest.mark.parametrize(
    ("holder", "rc"), [("rada-listener", 0), ("fmb-listener", 1), ("", 1)], ids=["expected", "legacy", "free"]
)
def test_health_names_the_holder_of_5027_and_fails_on_a_mismatch(bash, tmp_path, holder, rc):
    r, calls = run(
        bash,
        tmp_path,
        "do_health",
        extra=HEALTH,
        helpers="listener_unit",
        units=POST_SWAP,
        legacy="fmb-listener",
        holder=holder,
    )
    assert r.returncode == rc, r.stdout + r.stderr
    assert f"log port 5027: held by {holder or 'nothing'}; expected rada-listener" in calls


EXIT_MARKER = """set -euo pipefail
EGRESS_OPEN=0
log() { echo "log $*"; }
eval "$(sed -n '/^cleanup() {/,/^}/p' "$1")"
trap cleanup EXIT
log working
exit "$2"
"""


@pytest.mark.parametrize("code", [0, 1, 3])
def test_every_run_ends_its_log_with_the_exit_code(bash, code):
    r = subprocess.run(
        [bash, "-c", EXIT_MARKER, "marker", DEPLOY_SH.as_posix(), str(code)], capture_output=True, text=True, timeout=30
    )
    assert r.returncode == code
    assert r.stdout.splitlines() == ["log working", f"log deploy.sh exit {code}"]


def body(name: str) -> str:
    text = DEPLOY_SH.read_text(encoding="utf-8")
    start = text.index(f"\n{name}() {{\n")
    return text[start : text.index("\n}\n", start)]


@pytest.mark.parametrize("mode", ["do_deploy", "do_check"])
def test_both_modes_check_the_listener_before_any_fetch_and_the_unit_access_before_the_env(mode):
    steps = body(mode)
    assert steps.index("preflight") < steps.index("check_listener") < steps.index("fetch_release")
    assert steps.index('require_db_tree "$target"') < steps.index('check_unit_access "$target"')
    assert steps.index('check_unit_access "$target"') < steps.index('check_env "$target"')


def test_the_legacy_unit_is_restored_only_once_it_holds_5027_itself():
    assert 'holds_5027 "$LEGACY_UNIT"' in body("restore_legacy")
    assert "port_5027_listening" not in DEPLOY_SH.read_text(encoding="utf-8")
