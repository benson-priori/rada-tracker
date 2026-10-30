import os
import re
import subprocess

import pytest

from rada.ops import migrate as m
from tests.ops.conftest import REPO

LOCAL_POSTGRES = REPO / "deploy" / "local-postgres.sh"
PROCESS_ROLES = ("rada_listener", "rada_api", "rada_worker")
EVERY_ROLE = ("rada_admin", "rada_owner", *PROCESS_ROLES)
PASSWORD = "Q7mJx2LwT9bRk4NcV8sZp3HdY6fGa1Ue"
QUIET = ("set log_min_duration_statement = -1;", "set log_min_error_statement = panic;")
ADMIN_SQL = """set -euo pipefail
EXISTING=" $2 "
LOGS_IN="$3"
role_exists() { [[ "$EXISTING" == *" $1 "* ]]; }
admin_logs_in() { [ "$LOGS_IN" = yes ]; }
declare -A PW=([rada_admin]="$4")
eval "$(sed -n '/^admin_sql() {/,/^}/p' "$1")"
admin_sql
"""
PASSWORDS = """set -euo pipefail
die() { echo "refused: $*"; exit 1; }
ENV_FILE=/etc/rada/env
env_get() { [ "$1" != RADA_DB_API_DSN ] || printf '%s' "$API_DSN"; }
new_password() { echo Gen3ratedPassw0rdGen3ratedPassw0; }
eval "$(sed -n '/^password_from_dsn() {/p' "$1")"
eval "$(sed -n '/^declare -A PW$/,/^done$/p' "$1")"
echo "accepted ${PW[rada_api]}"
"""
CLUSTER = """set -euo pipefail
pg_lsclusters() { printf '%s\\n' "$CLUSTERS"; }
pg_createcluster() { echo "pg_createcluster $*"; }
dpkg-query() { [ "$INSTALLED" != yes ] || echo 'install ok installed'; }
apt-get() { echo "apt-get $*"; }
eval "$(sed -n '/^PG_CLUSTER=/,/^PG_PORT=/p' "$1")"
eval "$(sed -n '/^installed() {/p' "$1")"
eval "$(sed -n '/^installed postgresql-16 &&/,/^pg_lsclusters /p' "$1")"
"""
PGDG = """set -euo pipefail
dpkg-query() { [ "$INSTALLED" != yes ] || echo 'install ok installed'; }
apt-cache() {
  printf 'postgresql-16:\\n  Installed: (none)\\n  Candidate: %s\\n  Version table:\\n' "$CANDIDATE"
  for _ in $(seq 6000); do echo '     500 http://archive.ubuntu.com/ubuntu noble-updates/main amd64 Packages'; done
}
eval "$(sed -n '/^installed() {/,/^needs_pgdg() {/p' "$1")"
needs_pgdg && echo pgdg || echo archive
"""
MAIN = "16  main    5432 online postgres /var/lib/postgresql/16/main /var/log/postgresql/postgresql-16-main.log"
RADA = "16  rada    5433 online postgres /var/lib/postgresql/16/rada /var/log/postgresql/postgresql-16-rada.log"
INSTALL = "apt-get install -y -q --no-install-recommends postgresql-16 postgresql-client-16"
CREATE = "pg_createcluster 16 rada --port 5433"


def admin_sql(bash: str, existing=(), *, logs_in: bool = False) -> list[str]:
    """The statements local-postgres.sh pipes to the superuser's psql on a host where `existing` roles exist."""
    args = [LOCAL_POSTGRES.as_posix(), " ".join(existing), "yes" if logs_in else "no", PASSWORD]
    r = subprocess.run([bash, "-c", ADMIN_SQL, "admin_sql", *args], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def passwords(bash: str, api_dsn: str) -> str:
    """The DSN goes in the environment: Git Bash on Windows strips single quotes from its command line."""
    r = subprocess.run(
        [bash, "-c", PASSWORDS, "passwords", LOCAL_POSTGRES.as_posix()],
        env={**os.environ, "API_DSN": api_dsn},
        capture_output=True,
        text=True,
        timeout=30,
    )
    return r.stdout.strip()


def test_a_fresh_host_gets_only_the_admin_role_and_init_makes_the_rest(bash):
    assert admin_sql(bash) == [
        *QUIET,
        "create role rada_admin;",
        "alter role rada_admin with login createdb createrole;",
        f"alter role rada_admin with password '{PASSWORD}';",
    ]


def test_process_roles_an_older_run_made_are_granted_to_the_admin_with_admin_only(bash):
    assert admin_sql(bash, EVERY_ROLE, logs_in=True) == [
        *QUIET,
        "alter role rada_admin with login createdb createrole;",
        *(f"grant {role} to rada_admin with admin true, inherit false, set false;" for role in PROCESS_ROLES),
    ]


def test_every_role_statement_goes_to_psql_on_stdin_never_on_its_command_line():
    text = LOCAL_POSTGRES.read_text(encoding="utf-8")
    assert "admin_sql | psql_super" in text
    on_command_line = re.findall(r'psql_super -c "([^"]*)"', text)
    assert on_command_line == ["select 1 from pg_roles where rolname='$1'"]


@pytest.mark.parametrize(
    "password",
    ["abc'defghijklmnopq", "short", "with space inside ok", "x" * 65, "pass%word1234567890"],
    ids=["quote", "short", "space", "long", "percent"],
)
def test_a_password_in_the_env_file_that_is_not_letters_and_digits_is_refused_unechoed(bash, password):
    out = passwords(bash, f"postgresql://rada_api:{password}@127.0.0.1:5432/rada")
    assert out.startswith("refused: the password of rada_api in /etc/rada/env")
    assert password not in out


def test_a_good_password_is_kept_and_a_missing_one_is_generated(bash):
    assert passwords(bash, "postgresql://rada_api:Kept1Password2Here3@127.0.0.1:5432/rada") == (
        "accepted Kept1Password2Here3"
    )
    assert passwords(bash, "") == "accepted Gen3ratedPassw0rdGen3ratedPassw0"


def cluster_steps(bash: str, clusters: list[str], *, installed: bool) -> list[str]:
    """What the install and create-cluster lines run on a host with `clusters` (pg_lsclusters -h lines)."""
    r = subprocess.run(
        [bash, "-c", CLUSTER, "cluster", LOCAL_POSTGRES.as_posix()],
        env={**os.environ, "CLUSTERS": "\n".join(clusters), "INSTALLED": "yes" if installed else "no"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


@pytest.mark.parametrize(
    ("clusters", "installed", "steps"),
    [([MAIN], True, [CREATE]), ([MAIN, RADA], True, []), ([], False, [INSTALL, CREATE])],
    ids=["shared-host", "re-run", "fresh-host"],
)
def test_the_rada_cluster_is_created_once_and_an_installed_postgres_is_never_upgraded(bash, clusters, installed, steps):
    assert cluster_steps(bash, clusters, installed=installed) == steps


def pgdg_source(bash: str, *, installed: bool, candidate: str) -> str:
    """Whether local-postgres.sh adds the PGDG repository; apt-cache's policy runs long, as it does on a real host."""
    r = subprocess.run(
        [bash, "-c", PGDG, "pgdg", LOCAL_POSTGRES.as_posix()],
        env={**os.environ, "INSTALLED": "yes" if installed else "no", "CANDIDATE": candidate},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.mark.parametrize(
    ("installed", "candidate", "source"),
    [
        (True, "16.15-0ubuntu0.24.04.1", "archive"),
        (False, "16.15-0ubuntu0.24.04.1", "archive"),
        (False, "(none)", "pgdg"),
    ],
    ids=["shared-host", "archive-has-it", "archive-lacks-it"],
)
def test_pgdg_is_added_only_when_postgres_is_neither_installed_nor_in_the_archive(bash, installed, candidate, source):
    assert pgdg_source(bash, installed=installed, candidate=candidate) == source


def test_only_the_dedicated_rada_cluster_on_5433_is_touched_never_the_shared_main_cluster():
    code = [
        line for line in LOCAL_POSTGRES.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")
    ]
    text = "\n".join(code)
    assert "PG_CLUSTER=rada" in code and "PG_PORT=5433" in code
    assert "/16/main" not in text and "5432" not in text
    assert "PGCONF_DIR=/etc/postgresql/16/$PG_CLUSTER" in code
    assert "port = $PG_PORT" in code
    systemctl = [line for line in code if "systemctl" in line]
    assert systemctl and all('"postgresql@16-$PG_CLUSTER"' in line for line in systemctl)
    clients = [line for line in code if re.search(r"\b(pg_isready|psql)\s", line)]
    assert len(clients) == 4 and all('-p "$PG_PORT"' in line for line in clients)
    dsn_ports = re.findall(r"@127\.0\.0\.1:([^/]+)/", text)
    assert dsn_ports == ["${PG_PORT}"] * 5


ROLE_NAME = re.compile(r"\brada_(admin|owner|listener|api|worker)\b")


def probe(role: str) -> str:
    return f"zz_lpg_{role.removeprefix('rada_')}_{os.getpid()}"


def on_probes(statements: list[str]) -> list[str]:
    return [ROLE_NAME.sub(lambda found: probe(found.group(0)), s) for s in statements]


async def admin_does_what_init_does(con, owner: str, procs: list[str]) -> None:
    await m.assert_admin_of(con, procs)
    for role in procs:
        await con.execute(f"alter role {role} set statement_timeout = '2s'")
        await con.execute(await con.fetchval(m.SET_PASSWORD, role, m.scram_verifier(PASSWORD)))
    await m.ensure_owner_grant(con, owner)


async def test_on_postgres_16_init_as_the_admin_makes_and_alters_every_role_on_a_fresh_host(bash, rolled_back):
    con = rolled_back
    admin, owner, procs = probe("rada_admin"), probe("rada_owner"), [probe(r) for r in PROCESS_ROLES]
    for statement in on_probes(admin_sql(bash)):
        await con.execute(statement)
    await con.execute(f"set local role {admin}")
    await con.execute(f"create role {owner} nologin")
    for role in procs:
        await con.execute(f"create role {role} login")
    await admin_does_what_init_does(con, owner, procs)


async def test_on_postgres_16_roles_an_older_run_made_become_alterable_by_the_admin_and_nothing_more(bash, rolled_back):
    con = rolled_back
    admin, owner, procs = probe("rada_admin"), probe("rada_owner"), [probe(r) for r in PROCESS_ROLES]
    for statement in (
        f"create role {owner} nologin",
        *(f"create role {role} login" for role in procs),
        f"create role {admin} login createdb createrole",
        f"grant {owner} to {admin}",
    ):
        await con.execute(statement)
    await con.execute(f"set local role {admin}")
    with pytest.raises(RuntimeError, match="needs the ADMIN option"):
        await m.assert_admin_of(con, procs)
    await con.execute("reset role")
    for statement in on_probes(admin_sql(bash, EVERY_ROLE, logs_in=True)):
        await con.execute(statement)
    await con.execute(f"set local role {admin}")
    await admin_does_what_init_does(con, owner, procs)
    await con.execute("reset role")
    for role in procs:
        assert not await con.fetchval(
            "select pg_has_role($1::name, $2::name, 'USAGE') or pg_has_role($1::name, $2::name, 'SET')", admin, role
        )
