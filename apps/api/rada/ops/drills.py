import asyncio
import hashlib
import json
import logging
import os
import shutil
import stat
import subprocess
import tarfile
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg

from rada.core.db import Db
from rada.core.errors import RadaError
from rada.core.settings import Settings, settings
from rada.ops import health
from rada.ops.observability import release_sha

log = logging.getLogger("rada.ops.drills")
PG_BIN_CANDIDATES = (Path("/usr/lib/postgresql/16/bin"), Path(r"C:\Program Files\PostgreSQL\16\bin"))
DRILL_PREFIX = "rada_drill_"
COUNTS_FN = "core.table_counts"
RESTORE_CHECKS = ("core.assert_rada_owned", "core.assert_no_public_execute")
_READ_NOFOLLOW = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)


@dataclass
class Manifest:
    created_at: str
    database: str
    release: str
    dump_file: str
    dump_sha256: str
    dump_bytes: int
    counts: dict[str, int] = field(default_factory=dict)
    counts_available: bool = False
    roles_file: str = ""
    objects_file: str = ""
    objects_sha256: str = ""
    objects_count: int = 0
    objects_bytes: int = 0

    def dump(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=2, sort_keys=True), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Manifest":
        return cls(**json.loads(path.read_text(encoding="utf-8")))


@dataclass(frozen=True)
class ObjectsArchive:
    path: Path
    sha256: str
    count: int
    bytes: int


@dataclass(frozen=True)
class BackupResult:
    dump_path: Path
    manifest_path: Path
    manifest: Manifest
    uploaded: bool


@dataclass(frozen=True)
class DrillResult:
    ok: bool
    database: str
    manifest: Manifest
    restore_errors: int
    counts_checked: bool
    mismatches: dict[str, tuple[int, int | None]]
    seconds: float
    live_cluster: bool = False
    faults: tuple[str, ...] = ()

    def summary(self) -> str:
        if self.ok:
            how = (
                f"{len(self.manifest.counts)} relations"
                if self.counts_checked
                else "relation list only (core.table_counts missing)"
            )
            where = ", on the live cluster (outbox delivery was held while it copied)" if self.live_cluster else ""
            photos = (
                f", {self.manifest.objects_count} photos match"
                if self.manifest.objects_file
                else ", no photo archive in this backup"
            )
            return f"restore drill ok: {self.database} restored in {self.seconds:.0f}s, {how} match{photos}{where}"
        parts = []
        if self.restore_errors:
            parts.append(f"{self.restore_errors} pg_restore error line(s)")
        for rel, (want, got) in sorted(self.mismatches.items()):
            parts.append(f"{rel}: manifest {want}, restored {got}")
        parts.extend(self.faults)
        return "restore drill FAILED: " + "; ".join(parts)


def pg_bin(name: str, s: Settings | None = None) -> str:
    s = s or settings()
    exe = name + (".exe" if os.name == "nt" else "")
    candidates = [s.backup_pg_bin] if s.backup_pg_bin else []
    candidates += list(PG_BIN_CANDIDATES)
    for d in candidates:
        p = Path(d) / exe
        if p.exists():
            return str(p)
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(f"{name} not found; set RADA_BACKUP_PG_BIN to the PostgreSQL bin directory")


def split_dsn(dsn: str) -> tuple[str, dict[str, str]]:
    u = urlsplit(dsn)
    env: dict[str, str] = {}
    if u.password:
        env["PGPASSWORD"] = u.password
    netloc = u.hostname or ""
    if u.port:
        netloc += f":{u.port}"
    if u.username:
        netloc = f"{u.username}@{netloc}"
    return urlunsplit((u.scheme, netloc, u.path, u.query, "")), env


def with_database(dsn: str, name: str) -> str:
    u = urlsplit(dsn)
    return urlunsplit((u.scheme, u.netloc, "/" + name, u.query, ""))


def database_of(dsn: str) -> str:
    return urlsplit(dsn).path.lstrip("/") or "postgres"


def same_server(a: str, b: str) -> bool:
    ua, ub = urlsplit(a), urlsplit(b)
    return (ua.hostname or "").lower() == (ub.hostname or "").lower() and (ua.port or 5432) == (ub.port or 5432)


def drill_target(s: Settings, target_admin_dsn: str | None = None) -> tuple[str, bool]:
    """The admin DSN a drill restores into, and whether that is the live cluster.

    Outbox delivery waits for the oldest open writer in the whole cluster (ADR-0032), and every table's COPY is
    one write transaction, so a drill on the live cluster holds every consumer for as long as its longest copy.
    """
    admin_dsn = target_admin_dsn or s.drill_admin_dsn or s.db_admin_dsn
    return admin_dsn, same_server(admin_dsn, s.db_worker_dsn)


def run_pg(tool: str, args: list[str], dsn: str, s: Settings | None = None, **kw) -> subprocess.CompletedProcess:
    """Run a PostgreSQL client tool against `dsn`, with the password passed through the environment.

    `--dbname` goes before `args`, never after: pg_restore takes the dump file as a positional argument and
    rejects any option that follows it ("too many command-line arguments").
    """
    clean, env = split_dsn(dsn)
    return subprocess.run(
        [pg_bin(tool, s), f"--dbname={clean}", *args], env={**os.environ, **env}, capture_output=True, text=True, **kw
    )


async def table_counts(dsn: str) -> dict[str, int] | None:
    db = await Db.connect(dsn, min_size=1, max_size=1)
    try:
        rows = await db.call(COUNTS_FN)
    except RadaError as e:
        if "does not exist" in str(e):
            return None
        raise
    finally:
        await db.close()
    return {f"{r['schema_name']}.{r['relation']}": int(r["rows"]) for r in rows}


async def restore_faults(dsn: str) -> tuple[str, ...]:
    """Run the database's own checks on a restored copy. Each raises when the copy is unsafe to use, so its
    message is the fault, and a check the copy does not have is a fault too: the drill fails closed."""
    db = await Db.connect(dsn, min_size=1, max_size=1)
    faults = []
    try:
        for fn in RESTORE_CHECKS:
            try:
                await db.call_value(fn)
            except RadaError as e:
                faults.append(f"{fn}: {e}")
    finally:
        await db.close()
    return tuple(faults)


def trim(text: str, head: int = 400, tail: int = 400) -> str:
    """Keep both ends of a tool's stderr. The cause is usually in the first lines (pg_dump prints the error
    then echoes the failing query), so a tail-only slice hides it."""
    text = text.strip()
    if len(text) <= head + tail:
        return text
    return f"{text[:head]} [...] {text[-tail:]}"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _age_encrypt(path: Path, recipient: str) -> Path:
    out = path.with_suffix(path.suffix + ".age")
    subprocess.run(["age", "-r", recipient, "-o", str(out), str(path)], check=True, capture_output=True, text=True)
    path.unlink()
    return out


def _age_decrypt(path: Path, identity: Path) -> Path:
    out = path.with_suffix("")
    subprocess.run(
        ["age", "-d", "-i", str(identity), "-o", str(out), str(path)], check=True, capture_output=True, text=True
    )
    return out


def _rclone(*args: str) -> None:
    subprocess.run(["rclone", *args], check=True, capture_output=True, text=True)


def prune_local(out_dir: Path, keep_days: int) -> int:
    cutoff = time.time() - keep_days * 86400
    removed = 0
    for p in out_dir.glob("rada-*"):
        if p.is_file() and p.stat().st_mtime < cutoff:
            p.unlink()
            removed += 1
    return removed


def dump_roles(path: Path, dsn: str, s: Settings | None = None) -> Path | None:
    """Capture the cluster's roles next to the database dump, best effort.

    `pg_dump` saves one database, not cluster globals, so a rebuilt cluster has no `rada_*` roles and the
    processes cannot authenticate until someone recreates them (pre-mortem 2). `pg_dumpall --roles-only` is
    the missing half. Without passwords it reads `pg_roles` rather than `pg_authid`, so it runs as a managed
    cluster's admin, which is no superuser; the passwords are not lost, since `radactl db init` sets each from
    its DSN. A failure is still logged and recorded in the manifest rather than failing the backup: the database
    dump is what must not be lost.
    """
    r = run_pg("pg_dumpall", ["--roles-only", "--no-role-passwords", f"--file={path}"], dsn, s)
    if r.returncode != 0 or not path.exists():
        path.unlink(missing_ok=True)
        log.warning("roles not captured", extra={"error": trim(r.stderr, 200, 200)})
        return None
    return path


def archive_objects(path: Path, s: Settings) -> ObjectsArchive | None:
    """Pack the photo store into one uncompressed tar beside the dump, best effort.

    It runs after the dump, so every photo a dumped record names is already on disk; a photo written meanwhile is
    only an extra file. Only regular files are packed, never through a symlink, and dot files are left out: they
    are the store's health probes and half-written uploads. A missing or unreadable store is logged and recorded as
    no archive rather than failing the backup, for the same reason as `dump_roles`. A memory store has nothing to
    keep.
    """
    if s.object_store != "disk":
        log.info("photo archive skipped", extra={"object_store": s.object_store})
        return None
    root = Path(s.object_dir)
    count = size = 0
    try:
        if not root.is_dir():
            raise FileNotFoundError(f"{root} is not a directory")
        with tarfile.open(path, "w", format=tarfile.PAX_FORMAT) as tar:
            for here, dirs, files in os.walk(root, onerror=_raise):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for name in sorted(files):
                    if name.startswith("."):
                        continue
                    full = Path(here) / name
                    try:
                        if not stat.S_ISREG(full.lstat().st_mode):
                            continue
                        with os.fdopen(os.open(full, _READ_NOFOLLOW), "rb") as f:
                            info = tar.gettarinfo(arcname=full.relative_to(root).as_posix(), fileobj=f)
                            if not info.isreg():
                                continue
                            tar.addfile(info, f)
                    except FileNotFoundError:
                        continue
                    count += 1
                    size += info.size
    except OSError as e:
        path.unlink(missing_ok=True)
        log.error("photo archive failed", extra={"error": f"{type(e).__name__}: {e}"[:200], "dir": str(root)})
        return None
    return ObjectsArchive(path, sha256_of(path), count, size)


def _raise(e: OSError) -> None:
    raise e


def check_objects(manifest: Manifest, beside: Path, identity: Path) -> tuple[str, ...]:
    """Compare the backup's photo archive with its manifest: checksum and number of photos."""
    if not manifest.objects_file:
        return ()
    path = beside.with_name(manifest.objects_file)
    decrypted = False
    if not path.exists():
        encrypted = path.with_suffix(path.suffix + ".age")
        if not encrypted.exists():
            return (f"photo archive {path.name} not found next to its manifest",)
        path, decrypted = _age_decrypt(encrypted, identity), True
    try:
        if sha256_of(path) != manifest.objects_sha256:
            return (f"photo archive {path.name} does not match the manifest checksum",)
        with tarfile.open(path, "r:") as tar:
            count = sum(1 for m in tar if m.isreg())
        if count != manifest.objects_count:
            return (f"photo archive: manifest {manifest.objects_count} photos, archive {count}",)
        return ()
    finally:
        if decrypted:
            path.unlink(missing_ok=True)


def require_encrypted_upload(s: Settings) -> None:
    """ADR-0022: a dump leaves the host only encrypted to the age recipient."""
    if s.backup_remote and not s.backup_age_recipient:
        raise RuntimeError("RADA_BACKUP_AGE_RECIPIENT is required when RADA_BACKUP_REMOTE is set")


async def backup(
    s: Settings | None = None, *, out_dir: Path | None = None, label: str | None = None, upload: bool = True
) -> BackupResult:
    """Dump the database with its owners and privileges. Without them a restore hands every object to the
    restoring admin, which bypasses row level security, so every security-definer procedure would run with RLS
    off, and the `revoke ... from public` in grants.sql would be lost with nothing to show it.

    The dump cannot run as the owner: `force row level security` binds the owner too, and pg_dump refuses a table
    the policy would filter. It runs as `RADA_DB_BACKUP_DSN`, a role with BYPASSRLS and `pg_read_all_data` and
    nothing else, kept in `/etc/rada/backup.env` so no other process holds it. The counts stay with the owner,
    the only role that may call `core.table_counts`."""
    s = s or settings()
    owner_dsn = os.environ.get("RADA_DB_OWNER_DSN") or s.db_admin_dsn
    dump_dsn = os.environ.get("RADA_DB_BACKUP_DSN") or owner_dsn
    out_dir = Path(out_dir or s.backup_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = label or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dump_path = out_dir / f"rada-{stamp}.dump"
    manifest_path = out_dir / f"rada-{stamp}.manifest.json"
    async with health.job("nightly-backup", s=s):
        if upload:
            require_encrypted_upload(s)
        counts = await table_counts(owner_dsn)
        r = run_pg(
            "pg_dump",
            ["--format=custom", "--compress=6", f"--file={dump_path}"],
            dump_dsn,
            s,
        )
        if r.returncode != 0:
            dump_path.unlink(missing_ok=True)
            raise RuntimeError(f"pg_dump failed: {trim(r.stderr)}")
        objects = archive_objects(out_dir / f"rada-{stamp}.objects.tar", s)
        roles_path = dump_roles(out_dir / f"rada-{stamp}.roles.sql", dump_dsn, s)
        manifest = Manifest(
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
            database=database_of(owner_dsn),
            release=release_sha(s),
            dump_file=dump_path.name,
            dump_sha256=sha256_of(dump_path),
            dump_bytes=dump_path.stat().st_size,
            counts=counts or {},
            counts_available=counts is not None,
            roles_file=roles_path.name if roles_path else "",
            objects_file=objects.path.name if objects else "",
            objects_sha256=objects.sha256 if objects else "",
            objects_count=objects.count if objects else 0,
            objects_bytes=objects.bytes if objects else 0,
        )
        manifest.dump(manifest_path)
        files = [p for p in (dump_path, manifest_path, roles_path, objects and objects.path) if p is not None]
        if s.backup_age_recipient:
            files = [_age_encrypt(p, s.backup_age_recipient) for p in files]
        final_dump, final_manifest = files[0], files[1]
        uploaded = False
        if upload and s.backup_remote:
            prefix = f"{s.backup_remote.rstrip('/')}/{stamp[:4]}"
            for f in files:
                _rclone("copy", str(f), prefix)
            _rclone("delete", "--min-age", f"{s.backup_keep_days}d", s.backup_remote)
            uploaded = True
        prune_local(out_dir, 2 if uploaded else s.backup_keep_days)
        log.info(
            "backup done",
            extra={
                "dump": final_dump.name,
                "bytes": manifest.dump_bytes,
                "uploaded": uploaded,
                "counts": manifest.counts_available,
                "photos": manifest.objects_count if manifest.objects_file else None,
            },
        )
        return BackupResult(final_dump, final_manifest, manifest, uploaded)


def newest_manifest(in_dir: Path) -> Path | None:
    files = sorted(in_dir.glob("rada-*.manifest.json*"), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def fetch_newest_from_remote(s: Settings, in_dir: Path) -> None:
    year = datetime.now(UTC).strftime("%Y")
    _rclone("copy", "--max-age", "3d", f"{s.backup_remote.rstrip('/')}/{year}", str(in_dir))


def list_databases(admin_dsn: str, s: Settings | None = None) -> list[str]:
    r = run_pg("psql", ["-X", "-At", "-l"], admin_dsn, s)
    if r.returncode != 0:
        raise RuntimeError(f"psql -l failed: {trim(r.stderr)}")
    return [line.split("|", 1)[0] for line in r.stdout.splitlines() if line.strip()]


def drop_database(admin_dsn: str, name: str, s: Settings | None = None) -> None:
    clean, env = split_dsn(admin_dsn)
    u = urlsplit(clean)
    args = [pg_bin("dropdb", s), "--if-exists", "--force", "-h", u.hostname or "127.0.0.1", "-p", str(u.port or 5432)]
    if u.username:
        args += ["-U", u.username]
    subprocess.run([*args, name], check=True, capture_output=True, text=True, env={**os.environ, **env})


def create_database(admin_dsn: str, name: str, owner: str, s: Settings | None = None) -> None:
    clean, env = split_dsn(admin_dsn)
    u = urlsplit(clean)
    args = [
        pg_bin("createdb", s),
        "-T",
        "template0",
        "-O",
        owner,
        "-h",
        u.hostname or "127.0.0.1",
        "-p",
        str(u.port or 5432),
    ]
    if u.username:
        args += ["-U", u.username]
    subprocess.run([*args, name], check=True, capture_output=True, text=True, env={**os.environ, **env})


async def restore_drill(
    s: Settings | None = None,
    *,
    in_dir: Path | None = None,
    target_admin_dsn: str | None = None,
    keep: bool = False,
    owner_role: str = "rada_owner",
    restore_role: str | None = None,
    identity_file: Path = Path("/etc/rada/backup.key"),
) -> DrillResult:
    """Restore the newest dump into a throwaway database, compare it with the manifest, and run the database's
    own restore checks on the copy (`RESTORE_CHECKS`). The photo archive's checksum and photo count are checked
    against the manifest too; the photos themselves are restored by hand (`docs/runbooks/restore.md`).

    The restore keeps the dump's owners and privileges, so the restoring role must be able to `SET ROLE
    rada_owner`, and every `rada_*` role must exist on the target cluster.

    `owner_role` owns the restored database; `restore_role` is passed to pg_restore's `--role` and defaults to
    nothing on purpose. Restoring as the table owner fails to add foreign keys on tables with
    `force row level security`: the validation query is subject to the policy and pg_restore reports
    "query would be affected by row-level security policy", leaving the constraint out of the restored copy
    (measured 2026-10-16: 24 foreign keys in the source, 22 after a `--role=rada_owner` restore). The
    connecting admin role bypasses RLS when it is a superuser, which is the case locally and on a
    self-managed server, or when it holds BYPASSRLS, which DigitalOcean's `doadmin` does. Set `restore_role`
    only to a role that holds BYPASSRLS.
    """
    s = s or settings()
    in_dir = Path(in_dir or s.backup_dir)
    admin_dsn, live_cluster = drill_target(s, target_admin_dsn)
    if live_cluster:
        log.warning(
            "restore drill on the live cluster",
            extra={"effect": "outbox delivery is held while each table copies", "fix": "set RADA_DRILL_ADMIN_DSN"},
        )
    t0 = time.monotonic()
    async with health.job("restore-drill", s=s):
        manifest_path = newest_manifest(in_dir)
        if manifest_path is None and s.backup_remote:
            fetch_newest_from_remote(s, in_dir)
            manifest_path = newest_manifest(in_dir)
        if manifest_path is None:
            raise RuntimeError(f"no manifest under {in_dir}")
        if manifest_path.suffix == ".age":
            manifest_path = _age_decrypt(manifest_path, identity_file)
        manifest = Manifest.load(manifest_path)
        dump_path = manifest_path.with_name(manifest.dump_file)
        if not dump_path.exists():
            encrypted = dump_path.with_suffix(dump_path.suffix + ".age")
            if not encrypted.exists():
                raise RuntimeError(f"dump {dump_path.name} not found next to its manifest")
            dump_path = _age_decrypt(encrypted, identity_file)
        if sha256_of(dump_path) != manifest.dump_sha256:
            raise RuntimeError(f"dump {dump_path.name} does not match the manifest checksum")
        photo_faults = check_objects(manifest, manifest_path, identity_file)

        for leftover in list_databases(admin_dsn, s):
            if leftover.startswith(DRILL_PREFIX):
                log.warning("dropping leftover drill database", extra={"database": leftover})
                drop_database(admin_dsn, leftover, s)
        name = DRILL_PREFIX + datetime.now(UTC).strftime("%Y%m%d%H%M%S")
        create_database(admin_dsn, name, owner_role, s)
        try:
            target_dsn = with_database(admin_dsn, name)
            role_args = [f"--role={restore_role}"] if restore_role else []
            r = run_pg(
                "pg_restore",
                [*role_args, "--jobs=2", str(dump_path)],
                target_dsn,
                s,
            )
            errors = [line for line in r.stderr.splitlines() if "error" in line.lower()]
            restored = await table_counts(target_dsn)
            faults = photo_faults + await restore_faults(target_dsn)
            mismatches: dict[str, tuple[int, int | None]] = {}
            counts_checked = manifest.counts_available and restored is not None
            if counts_checked:
                for rel, want in manifest.counts.items():
                    got = restored.get(rel)
                    if got != want:
                        mismatches[rel] = (want, got)
            ok = r.returncode == 0 and not errors and not mismatches and not faults
            result = DrillResult(
                ok,
                name,
                manifest,
                len(errors),
                counts_checked,
                mismatches,
                round(time.monotonic() - t0, 1),
                live_cluster,
                faults,
            )
        finally:
            if not keep:
                drop_database(admin_dsn, name, s)
        log.info(result.summary(), extra={"database": name, "ok": result.ok})
        if not result.ok:
            raise RuntimeError(result.summary())
        return result


async def readiness(s: Settings | None = None) -> dict[str, dict]:
    s = s or settings()
    out: dict[str, dict] = {}
    for process, dsn in (("listener", s.db_listener_dsn), ("api", s.db_api_dsn), ("worker", s.db_worker_dsn)):
        try:
            db = await asyncio.wait_for(Db.connect(dsn, min_size=1, max_size=1), 5)
        except (OSError, asyncpg.PostgresError, TimeoutError) as e:
            out[process] = {
                "status": "fail",
                "checks": {"connect": {"ok": False, "detail": f"{type(e).__name__}: {e}"[:200]}},
            }
            continue
        try:
            _, body = await health.Health(process, db=db).ready()
            out[process] = body
        finally:
            await db.close()
    return out
