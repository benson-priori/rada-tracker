import os
import re
import subprocess
import sys

import pytest

from tests.ops.conftest import REPO

HARNESS = REPO / "deploy" / "tests" / "deploy_harness.sh"
WEB_MODES_ROOT = REPO / "deploy" / "tests" / "web_modes_root.sh"
FAKE_FRONTEND = REPO / "deploy" / "tests" / "fake_frontend.sh"
DEPLOY_SCRIPTS = (
    "deploy.sh",
    "bootstrap-droplet.sh",
    "local-postgres.sh",
    "rada-egress",
    "rada-firewall",
    "pack-web.sh",
    "nginx-rada.sh",
    "smoke-web.sh",
    "fetch-web-artefact.sh",
)
SCRIPTS = [*(REPO / "deploy" / n for n in DEPLOY_SCRIPTS), HARNESS, WEB_MODES_ROOT]


@pytest.mark.parametrize("script", [*SCRIPTS, FAKE_FRONTEND], ids=lambda p: p.name)
def test_deploy_scripts_parse(bash, script):
    r = subprocess.run([bash, "-n", str(script)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


DEPLOY_FILES = sorted(p for p in (REPO / "deploy").rglob("*") if p.is_file())


@pytest.mark.parametrize("path", DEPLOY_FILES, ids=lambda p: p.name)
def test_no_carriage_returns_under_deploy(path):
    """Everything in deploy/ is consumed by Linux: bash refuses a script whose shebang ends in \\r, and
    systemd keeps the \\r inside a unit's values. Git Bash tolerates CR, so this must be asserted, not eyeballed."""
    assert b"\r" not in path.read_bytes(), f"{path.name} has CRLF line endings; convert it to LF"


def test_workflow_has_no_carriage_returns():
    assert b"\r" not in (REPO / ".github" / "workflows" / "ci.yml").read_bytes(), (
        "ci.yml has CRLF; every `run:` block would pass \\r to bash"
    )


def test_ci_shellchecks_every_deploy_script():
    workflow = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    runs = re.findall(r"^\s*- run: shellcheck (.+)$", workflow, re.MULTILINE)
    assert len(runs) == 1, "expected one shellcheck step in ci.yml"
    checked = set(runs[0].split())
    expected = {p.relative_to(REPO).as_posix() for p in [*SCRIPTS, FAKE_FRONTEND]}
    assert not expected - checked, f"ci.yml's shellcheck step misses {sorted(expected - checked)}"


def test_the_bash_we_found_is_not_the_wsl_stub(bash):
    r = subprocess.run(
        [bash, "-c", "echo ok; command -v tar sed awk >/dev/null && echo tools"], capture_output=True, text=True
    )
    assert r.returncode == 0 and "ok" in r.stdout, r.stdout + r.stderr
    assert "tools" in r.stdout, "this bash has no coreutils; the harness would fail for the wrong reason"


def test_deploy_script_control_flow(bash):
    if sys.platform == "win32":
        pytest.skip("the deploy harness needs Linux symlinks and GNU coreutils; it runs in CI")
    r = subprocess.run([bash, str(HARNESS)], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "all scenarios passed" in r.stdout


DEPLOY_SH = REPO / "deploy" / "deploy.sh"
SHA = "0123456789abcdef0123456789abcdef01234567"
CHECK_RELEASE = """set -euo pipefail
die() { echo "refused: $*"; exit 1; }
SOURCE_DIR="$2"
eval "$(sed -n '/^check_release() {/,/^}/p' "$1")"
check_release "$3"
echo accepted
"""


def check_release(bash: str, release: str, source_dir: str) -> str:
    r = subprocess.run(
        [bash, "-c", CHECK_RELEASE, "check", DEPLOY_SH.as_posix(), source_dir, release],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return r.stdout.strip()


@pytest.mark.parametrize("release", ["v1", "test-drive-1", "2026.10.23_a", SHA])
def test_a_plain_label_is_accepted_from_a_source_copy(bash, release):
    assert check_release(bash, release, "/srv/rada-src") == "accepted"


@pytest.mark.parametrize("release", ["../escape", "a/b", "..", "v1..v2", ".hidden", "-rf", "", "x" * 65, "v1 v2"])
def test_a_release_that_is_not_a_plain_label_is_refused(bash, release):
    assert check_release(bash, release, "/srv/rada-src").startswith("refused: release")


@pytest.mark.parametrize("release", ["main", "v1.2.3", SHA[:12], SHA.upper(), SHA + "0"])
def test_a_git_release_must_be_a_full_commit_sha(bash, release):
    assert check_release(bash, release, "").startswith("refused:")


def test_a_full_commit_sha_is_accepted_from_git(bash):
    assert check_release(bash, SHA, "") == "accepted"


DB_HELPERS = "/^migrate() {/,/^}/p;/^require_db_tree() {/,/^}/p;/^db_radactl() {/,/^}/p"
MIGRATE = f"""set -euo pipefail
log() {{ :; }}
die() {{ echo "$*" >&2; exit 1; }}
ENV_FILE=/etc/rada/env
APP_DIR=apps/api
eval "$(sed -n '{DB_HELPERS}' "$1")"
migrate "$2"
"""
RADACTL_STUB = '#!/usr/bin/env bash\necho "$* as ${RADA_DB_ADMIN_DSN:-unset}" >> "$(dirname "$0")/calls"\n'
DB_DIR_STUB = '#!/usr/bin/env bash\necho "$* in ${RADA_DB_DIR:-unset}" >> "$(dirname "$0")/calls"\n'
ADMIN_DSN = "postgresql://doadmin:pw@db.example:25060/defaultdb?sslmode=verify-full"
OWNER_DSN = "postgresql://doadmin:pw@db.example:25060/rada?sslmode=verify-full"


def migrate(
    bash: str, tmp_path, script: str = MIGRATE, stub: str = RADACTL_STUB, sql: bool = True, **dsns: str
) -> tuple[subprocess.CompletedProcess, list[str]]:
    migrations = tmp_path / "apps" / "api" / "db" / "migrations"
    migrations.mkdir(parents=True)
    if sql:
        (migrations / "0001_init.sql").write_text("select 1;\n")
    bin_dir = tmp_path / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "radactl").write_bytes(stub.encode())
    (bin_dir / "radactl").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("RADA_DB_")} | dsns
    r = subprocess.run(
        [bash, "-c", script, "migrate", DEPLOY_SH.as_posix(), tmp_path.as_posix()],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    calls = bin_dir / "calls"
    return r, calls.read_text().splitlines() if calls.exists() else []


def test_every_deploy_runs_init_as_the_cluster_admin_then_migrates_as_the_owner(bash, tmp_path):
    r, calls = migrate(bash, tmp_path, RADA_DB_ADMIN_DSN=ADMIN_DSN, RADA_DB_OWNER_DSN=OWNER_DSN)
    assert r.returncode == 0, r.stderr
    assert calls == [f"db init as {ADMIN_DSN}", f"db lint as {ADMIN_DSN}", f"db migrate as {OWNER_DSN}"]


def test_every_radactl_db_call_reads_the_release_db_tree(bash, tmp_path):
    r, calls = migrate(bash, tmp_path, stub=DB_DIR_STUB, RADA_DB_ADMIN_DSN=ADMIN_DSN, RADA_DB_OWNER_DSN=OWNER_DSN)
    tree = (tmp_path / "apps" / "api" / "db").as_posix()
    assert r.returncode == 0, r.stderr
    assert calls == [f"db init in {tree}", f"db lint in {tree}", f"db migrate in {tree}"]


def test_a_release_without_migrations_stops_the_deploy_before_any_database_call(bash, tmp_path):
    """The venv has no db/ tree of its own, so without the release's SQL, lint and migrate would pass having done
    nothing."""
    r, calls = migrate(bash, tmp_path, sql=False, RADA_DB_ADMIN_DSN=ADMIN_DSN, RADA_DB_OWNER_DSN=OWNER_DSN)
    assert r.returncode != 0 and "holds no .sql file" in r.stderr
    assert calls == []


@pytest.mark.parametrize("missing", ["RADA_DB_ADMIN_DSN", "RADA_DB_OWNER_DSN"])
def test_a_missing_database_dsn_stops_the_deploy_before_any_database_call(bash, tmp_path, missing):
    dsns = {"RADA_DB_ADMIN_DSN": ADMIN_DSN, "RADA_DB_OWNER_DSN": OWNER_DSN}
    del dsns[missing]
    r, calls = migrate(bash, tmp_path, **dsns)
    assert r.returncode != 0 and f"{missing} must be set in /etc/rada/env" in r.stderr
    assert calls == []


def test_the_release_is_checked_before_anything_changes():
    text = DEPLOY_SH.read_text(encoding="utf-8")
    body = text[text.index("do_deploy() {") :]
    assert body.index("check_release") < body.index("preflight") < body.index("fetch_release")
    assert 'rm -rf "$target"' in body[: body.index("fetch_release")]


CHECK_THEN_MIGRATE = f"""set -euo pipefail
log() {{ :; }}
die() {{ echo "$*" >&2; exit 1; }}
ENV_FILE=/etc/rada/env
APP_DIR=apps/api
eval "$(sed -n '/^check_env() {{/,/^}}/p;{DB_HELPERS}' "$1")"
check_env "$2"
migrate "$2"
"""
REFUSING_STUB = RADACTL_STUB + 'if [ "$1 $2" = "ops env-check" ]; then exit 1; fi\n'


def test_a_bad_env_file_stops_the_deploy_before_any_database_call(bash, tmp_path):
    r, calls = migrate(
        bash, tmp_path, CHECK_THEN_MIGRATE, REFUSING_STUB, RADA_DB_ADMIN_DSN=ADMIN_DSN, RADA_DB_OWNER_DSN=OWNER_DSN
    )
    assert r.returncode != 0
    assert calls == [f"ops env-check --file /etc/rada/env as {ADMIN_DSN}"]


def test_every_deploy_checks_the_env_file_before_it_migrates():
    text = DEPLOY_SH.read_text(encoding="utf-8")
    body = text[text.index("do_deploy() {") :]
    assert body.index('check_env "$target"') < body.index('migrate "$target"')


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_deploy_scripts_never_pipe_into_grep_q(script):
    """Under pipefail, `cmd | grep -q` fails whenever grep quits at the first match before cmd has written all its
    output: cmd dies of SIGPIPE (141) and the pipeline reads as no match. awk reads to the end."""
    text = script.read_text(encoding="utf-8")
    assert "set -euo pipefail" in text
    assert re.findall(r"\|\s*grep(?:\s+-\w+)*\s+(?:-\w*q\w*|--quiet|--silent)\b", text) == []


HAS_WORD = """set -euo pipefail
eval "$(sed -n '/^has_word() {/p' "$1")"
printf '%s\\n' "$3" | has_word "$2" && echo found || echo absent
"""


@pytest.mark.parametrize(
    ("word", "output", "expected"),
    [
        ("nftset", "Compile time options: IPv6 GNU-getopt ipset nftset auth DNSSEC", "found"),
        ("nftset", "Compile time options: IPv6 GNU-getopt no-ipset no-nftset auth DNSSEC", "absent"),
        ("nftset", "", "absent"),
    ],
)
def test_bootstrap_matches_dnsmasq_options_as_whole_words(bash, word, output, expected):
    """dnsmasq lists a missing compile option as `no-<name>`, so a substring match passes a build without nftset."""
    script = REPO / "deploy" / "bootstrap-droplet.sh"
    r = subprocess.run(
        [bash, "-c", HAS_WORD, "has_word", str(script), word, output], capture_output=True, text=True, timeout=30
    )
    assert r.stdout.strip() == expected, r.stdout + r.stderr


def test_bootstrap_checks_dnsmasq_with_has_word():
    text = (REPO / "deploy" / "bootstrap-droplet.sh").read_text(encoding="utf-8")
    assert "dnsmasq --version | has_word nftset || die" in text
