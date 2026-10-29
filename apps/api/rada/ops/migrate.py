import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg

MIGRATION_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
DYNAMIC_SQL_RE = re.compile(r"^\s*execute\s", re.IGNORECASE | re.MULTILINE)
REVIEWED_RE = re.compile(r"--\s*dynamic-sql-reviewed-by:\s*\S+")
FUNCTION_RE = re.compile(r"\bcreate\s+(?:or\s+replace\s+)?function\s+([a-z_]\w*)\.([a-z_]\w*)\s*\(", re.IGNORECASE)
CALL_RE = re.compile(r"\b([a-z_]\w*)\.([a-z_]\w*)\s*\(", re.IGNORECASE)
BARE_CALL_RE = re.compile(r"(?<![\w.$])([a-z_]\w*)\s*\(", re.IGNORECASE)
SEARCH_PATH_RE = re.compile(r"\bset\s+search_path\s*(?:=|to)\s*([a-z_]\w*(?:\s*,\s*[a-z_]\w*)*)", re.IGNORECASE)
DOLLAR_RE = re.compile(r"\$([a-z_]\w*|)\$(.*?)\$\1\$", re.IGNORECASE | re.DOTALL)
LANGUAGE_RE = re.compile(r"\blanguage\s+([a-z]\w*)", re.IGNORECASE)
COMMENT_RE = re.compile(r"--[^\n]*")
STRING_RE = re.compile(r"'(?:[^']|'')*'")

BOOTSTRAP = """
create schema if not exists core;
create table if not exists core.schema_migrations(
    version integer primary key,
    name text not null,
    checksum text not null,
    applied_at timestamptz not null default now()
);
create table if not exists core.proc_versions(
    path text primary key,
    checksum text not null,
    applied_at timestamptz not null default now()
);
"""


# A migration that queues behind a live call must fail, not hang: deploy.sh runs the migrator before it switches
# the symlink, with the old release still serving, and a wait with no timeout leaves the deploy neither done nor
# rolled back. A migration that legitimately needs longer raises its own limit in its own file.
MIGRATION_TIMEOUTS = "set local lock_timeout = '5s'; set local statement_timeout = '120s';"

# Per-role defaults, applied to the roles so a connection that sets nothing still has a limit. They are defaults,
# not caps: a session may set its own (`Db.connect(statement_timeout_ms=...)` does), and a silent network fires
# none of them, which is why every pool also has a client-side `command_timeout` (`rada.core.db`).
# rada_owner is left alone because the migrator runs long DDL.
ROLE_LIMITS = {
    "rada_listener": ("2s", None),
    "rada_api": ("5s", "30s"),
    "rada_worker": ("60s", "300s"),
}
# Any session on the database that is not a process role (psql as the superuser, the owner): an open writer holds
# the outbox horizon for the whole cluster, so an abandoned "begin;" must not hold it for ever.
DATABASE_IDLE_IN_TRANSACTION = "5min"

# PostgreSQL 16's default scram_iterations and salt length, so a verifier built here matches one the server builds.
SCRAM_ITERATIONS = 4096
SCRAM_SALT_BYTES = 16
LOGIN_PROBE_SECONDS = 10
SET_PASSWORD = "select format('alter role %I with password %L', $1::text, $2::text)"


@dataclass(frozen=True)
class SqlFile:
    path: Path
    rel: str
    text: str
    checksum: str


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load(path: Path, root: Path) -> SqlFile:
    text = path.read_text(encoding="utf-8")
    return SqlFile(path, path.relative_to(root).as_posix(), text, sha(text))


def migrations(db_dir: Path) -> list[tuple[int, SqlFile]]:
    out = []
    for p in sorted((db_dir / "migrations").glob("*.sql")):
        m = MIGRATION_RE.match(p.name)
        if not m:
            raise ValueError(f"bad migration name {p.name}; expected NNNN_snake_case.sql")
        out.append((int(m.group(1)), load(p, db_dir)))
    return out


def repeatables(db_dir: Path) -> list[SqlFile]:
    """Types, procedures and policies in apply order: `core` first in each, because every schema calls it and a
    SQL-language body is checked against the catalogue when it is created; then by path."""
    files = []
    for sub in ("types", "procs", "policies"):
        d = db_dir / sub
        if d.exists():
            paths = sorted(d.rglob("*.sql"), key=lambda p: (p.relative_to(d).parts[0] != "core", p))
            files.extend(load(p, db_dir) for p in paths)
    grants = db_dir / "grants.sql"
    if grants.exists():
        files.append(load(grants, db_dir))
    return files


def check_line_endings(files: list[SqlFile]) -> list[str]:
    """SQL files with a carriage return.

    A CR inside a dollar-quoted PL/pgSQL body or a string literal is not whitespace: it becomes part of the
    stored function source or of the value. Windows makes this easy to do by accident, because Python's
    Path.write_text translates newlines unless it is told not to. Cheaper to refuse here than to discover it
    on the droplet, which receives the working tree as a tarball rather than as a clone.
    """
    return [f.rel for f in files if chr(13) in f.text]


def check_dynamic_sql(files: list[SqlFile]) -> list[str]:
    bad = []
    for f in files:
        if DYNAMIC_SQL_RE.search(f.text) and not REVIEWED_RE.search(f.text):
            bad.append(f.rel)
    return bad


def _blank(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def check_sql_order(files: list[SqlFile]) -> list[str]:
    """SQL-language functions that call a function created after them, in apply order.

    A `language sql` body is parsed against the catalogue when it is created, so on a fresh database a call to a
    function a later file creates fails. An existing database already holds the callee and hides it. PL/pgSQL
    bodies resolve their calls when they run, so they may call anything. `files` is in apply order (the
    migrations, then `repeatables`). Calls to functions created in these files are checked: schema-qualified
    ones, and bare ones through the schemas of the function's own `set search_path` (pg_catalog aside), in order.
    """
    created: dict[tuple[str, str], tuple[int, int, str]] = {}
    bodies = []
    for i, f in enumerate(files):
        text = COMMENT_RE.sub(_blank, f.text)
        heads = list(FUNCTION_RE.finditer(text))
        for n, head in enumerate(heads):
            name = (head.group(1).lower(), head.group(2).lower())
            created.setdefault(name, (i, head.start(), f"{f.rel}:{_line(text, head.start())}"))
            end = heads[n + 1].start() if n + 1 < len(heads) else len(text)
            body = DOLLAR_RE.search(text, head.end(), end)
            if body is None:
                continue
            outside = text[head.end() : body.start()] + text[body.end() : end]
            language = LANGUAGE_RE.search(outside)
            if language and language.group(1).lower() == "sql":
                path = SEARCH_PATH_RE.search(outside)
                schemas = [s.strip().lower() for s in path.group(1).split(",")] if path else []
                bodies.append((i, head, name, f, text, body, [s for s in schemas if s != "pg_catalog"]))
    bad = []
    for i, head, name, f, text, body, schemas in bodies:
        inner = STRING_RE.sub(_blank, body.group(2))
        calls = [(c.start(), (c.group(1).lower(), c.group(2).lower())) for c in CALL_RE.finditer(inner)]
        for c in BARE_CALL_RE.finditer(inner):
            found = [(s, c.group(1).lower()) for s in schemas if (s, c.group(1).lower()) in created]
            if found:
                calls.append((c.start(), found[0]))
        for start, callee in sorted(calls):
            where = created.get(callee)
            if callee == name or where is None or where[:2] < (i, head.start()):
                continue
            pos = body.start(2) + start
            bad.append(
                f"{f.rel}:{_line(text, pos)}: {'.'.join(name)} (language sql) calls {'.'.join(callee)}, "
                f"created later at {where[2]}"
            )
    return bad


async def migrate(dsn: str, db_dir: Path, owner_role: str = "rada_owner", log=print) -> dict:
    con = await asyncpg.connect(dsn)
    try:
        async with con.transaction():
            await con.execute(f"set local role {owner_role}")
            await con.execute(MIGRATION_TIMEOUTS)
            await con.execute(BOOTSTRAP)
        applied = {
            r["version"]: r["checksum"] for r in await con.fetch("select version, checksum from core.schema_migrations")
        }
        ran = []
        for version, f in migrations(db_dir):
            if version in applied:
                if applied[version] != f.checksum:
                    raise RuntimeError(f"migration {f.rel} changed after it was applied; add a new migration instead")
                continue
            async with con.transaction():
                await con.execute(f"set local role {owner_role}")
                await con.execute(MIGRATION_TIMEOUTS)
                try:
                    await con.execute(f.text)
                except asyncpg.PostgresError as e:
                    raise RuntimeError(f"{f.rel}: {e.__class__.__name__}: {e}") from e
                await con.execute("reset role")
                await con.execute(
                    "insert into core.schema_migrations(version, name, checksum) values($1,$2,$3)",
                    version,
                    f.path.name,
                    f.checksum,
                )
            ran.append(f.rel)
            log(f"applied migration {f.rel}")
        reps = repeatables(db_dir)
        crlf = check_line_endings([f for _, f in migrations(db_dir)] + reps)
        if crlf:
            raise RuntimeError("carriage returns in: " + ", ".join(crlf))
        bad = check_dynamic_sql(reps)
        if bad:
            raise RuntimeError("dynamic SQL without review line in: " + ", ".join(bad))
        known = {r["path"]: r["checksum"] for r in await con.fetch("select path, checksum from core.proc_versions")}
        changed = [f for f in reps if known.get(f.rel) != f.checksum]
        if changed:
            async with con.transaction():
                await con.execute(f"set local role {owner_role}")
                await con.execute(MIGRATION_TIMEOUTS)
                for f in reps:
                    try:
                        await con.execute(f.text)
                    except asyncpg.PostgresError as e:
                        raise RuntimeError(f"{f.rel}: {e.__class__.__name__}: {e}") from e
                await con.execute("reset role")
                for f in changed:
                    await con.execute(
                        "insert into core.proc_versions(path, checksum) values($1,$2) "
                        "on conflict(path) do update set checksum=excluded.checksum, applied_at=now()",
                        f.rel,
                        f.checksum,
                    )
            for f in changed:
                log(f"applied {f.rel}")
        post = db_dir / "post_migrate.sql"
        if post.exists():
            async with con.transaction():
                await con.execute(f"set local role {owner_role}")
                await con.execute(MIGRATION_TIMEOUTS)
                await con.execute(post.read_text(encoding="utf-8"))
                await con.execute("reset role")
        return {"migrations": ran, "repeatables": [f.rel for f in changed]}
    finally:
        await con.close()


async def role_exists(con, role: str) -> bool:
    return await con.fetchval("select exists(select 1 from pg_roles where rolname=$1)", role)


def password_of(dsn: str) -> str | None:
    """The password in a DSN, or None. Never logged: a rebuilt cluster needs these set, not printed."""
    from urllib.parse import unquote, urlsplit

    try:
        pw = urlsplit(dsn).password
    except ValueError:
        return None
    return unquote(pw) if pw else None


def process_dsns() -> dict[str, str]:
    from rada.core.settings import settings

    s = settings()
    return {"rada_listener": s.db_listener_dsn, "rada_api": s.db_api_dsn, "rada_worker": s.db_worker_dsn}


def scram_verifier(password: str, *, salt: bytes | None = None, iterations: int = SCRAM_ITERATIONS) -> str:
    """The SCRAM-SHA-256 secret PostgreSQL stores for `password`, in the form psql's password command sends, so
    the password itself never reaches the server, its log or `pg_stat_statements`. The server stores a well-formed
    verifier as given. Printable ASCII only: SASLprep leaves it unchanged, so a client's login proof matches."""
    if not password or not all(" " <= c <= "~" for c in password):
        raise ValueError("a process role's DSN password must be printable ASCII")
    salt = secrets.token_bytes(SCRAM_SALT_BYTES) if salt is None else salt
    salted = hashlib.pbkdf2_hmac("sha256", password.encode("ascii"), salt, iterations)
    stored_key = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    server_key = hmac.digest(salted, b"Server Key", "sha256")
    salt_b64, stored_b64, server_b64 = (base64.b64encode(b).decode("ascii") for b in (salt, stored_key, server_key))
    return f"SCRAM-SHA-256${iterations}:{salt_b64}${stored_b64}:{server_b64}"


async def logs_in(dsn: str, timeout: float = LOGIN_PROBE_SECONDS) -> bool:
    """Whether the server accepts the DSN's credentials. A missing database still means it did: the server checks
    the password before it looks the database up, and init creates the database after setting passwords."""
    try:
        con = await asyncpg.connect(dsn, timeout=timeout)
    except asyncpg.InvalidCatalogNameError:
        return True
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError):
        return False
    await con.close()
    return True


async def assert_admin_of(con, roles: list[str]) -> None:
    """PostgreSQL 16 lets a non-superuser alter a role's settings or password only with the ADMIN option on it,
    which a CREATEROLE admin holds on the roles it created and not on roles a superuser created."""
    lacking = await con.fetchval(
        "select coalesce(array_agg(rolname::text order by rolname), '{}') from pg_roles "
        "where rolname = any($1::text[]) and not pg_has_role(current_user, oid, 'MEMBER WITH ADMIN OPTION')",
        roles,
    )
    if lacking:
        raise RuntimeError(
            f"this admin cannot alter {', '.join(lacking)}: PostgreSQL 16 needs the ADMIN option on each. Let init "
            "create them as this admin, or grant each to it with admin true, inherit false, set false"
        )


async def holds_owner(con, owner: str) -> bool:
    return await con.fetchval(
        "select pg_has_role(current_user, $1, 'SET') and pg_has_role(current_user, $1, 'USAGE')", owner
    )


async def ensure_owner_grant(con, owner: str = "rada_owner") -> None:
    """The migrator needs SET on the owner (`set local role`, `create database ... owner`, pg_restore's ALTER
    OWNER) and its privileges after `reset role` (USAGE, through INHERIT). PostgreSQL 16 gives a CREATEROLE admin
    only ADMIN on a role it creates, and refuses a grant from an admin without ADMIN, so grant only what is missing."""
    refused = (
        f"this admin needs SET and INHERIT on {owner}: let init create {owner} as this admin, or grant it to this "
        "admin with inherit true, set true"
    )
    if await holds_owner(con, owner):
        return
    try:
        await con.execute(f"grant {owner} to current_user with inherit true, set true")
    except asyncpg.InsufficientPrivilegeError as e:
        raise RuntimeError(refused) from e
    if not await holds_owner(con, owner):
        raise RuntimeError(refused)


async def init_database(admin_dsn: str, db_name: str, log=print, dsns: dict[str, str] | None = None):
    dsn_of = dsns if dsns is not None else process_dsns()
    con = await asyncpg.connect(admin_dsn)
    try:
        await assert_admin_of(con, sorted({*ROLE_LIMITS, *dsn_of}))
        for role, login in (("rada_owner", False), ("rada_listener", True), ("rada_api", True), ("rada_worker", True)):
            if not await role_exists(con, role):
                await con.execute(f"create role {role} {'login' if login else 'nologin'}")
                log(f"created role {role}")
        for role, (statement, idle) in ROLE_LIMITS.items():
            await con.execute(f"alter role {role} set statement_timeout = '{statement}'")
            if idle:
                await con.execute(f"alter role {role} set idle_in_transaction_session_timeout = '{idle}'")
        for role, dsn in dsn_of.items():
            password = password_of(dsn)
            if not password or await logs_in(dsn):
                continue
            try:
                verifier = scram_verifier(password)
            except ValueError as e:
                raise ValueError(f"{role}: {e}") from None
            await con.execute(await con.fetchval(SET_PASSWORD, role, verifier))
            log(f"set the password of {role} from its DSN, as a SCRAM verifier")
        await ensure_owner_grant(con)
        if not await con.fetchval("select exists(select 1 from pg_database where datname=$1)", db_name):
            await con.execute(f'create database "{db_name}" owner rada_owner')
            log(f"created database {db_name}")
        await con.execute(
            f"alter database \"{db_name}\" set idle_in_transaction_session_timeout = '{DATABASE_IDLE_IN_TRANSACTION}'"
        )
    finally:
        await con.close()


LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def check_reset_target(admin_dsn: str, dev_port: int, allow_other_port: bool) -> None:
    parts = urlsplit(admin_dsn)
    host, port = parts.hostname or "", parts.port or 5432
    if host not in LOCAL_HOSTS:
        raise RuntimeError(f"refusing to drop a database on {host or 'an unnamed host'}: resets are local only")
    if port != dev_port and not allow_other_port:
        raise RuntimeError(
            f"refusing to drop a database on {host}:{port}: the Rada dev instance is on port {dev_port}. "
            "Start it, or set RADA_ALLOW_DB_RESET=1 only for a disposable instance such as CI."
        )


async def drop_database(admin_dsn: str, db_name: str, log=print, *, dev_port: int = 54329, allow_other_port=False):
    check_reset_target(admin_dsn, dev_port, allow_other_port)
    con = await asyncpg.connect(admin_dsn)
    try:
        await con.execute(f'drop database if exists "{db_name}" with (force)')
        log(f"dropped database {db_name}")
    finally:
        await con.close()
