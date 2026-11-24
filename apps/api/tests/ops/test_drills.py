import contextlib
import json
import os
import re
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

from rada.core.settings import Settings
from rada.ops import drills
from tests.conftest import TEST_DB, _dsn_for


def test_split_dsn_moves_the_password_into_the_environment():
    clean, env = drills.split_dsn("postgresql://rada_admin:s3cret@127.0.0.1:5432/rada?sslmode=require")
    assert clean == "postgresql://rada_admin@127.0.0.1:5432/rada?sslmode=require"
    assert env == {"PGPASSWORD": "s3cret"}
    clean, env = drills.split_dsn("postgresql://postgres@127.0.0.1:54329/rada_test")
    assert clean == "postgresql://postgres@127.0.0.1:54329/rada_test" and env == {}


def test_with_database_and_database_of():
    dsn = "postgresql://u:p@host:5432/rada?sslmode=require"
    assert drills.with_database(dsn, "rada_drill_1") == "postgresql://u:p@host:5432/rada_drill_1?sslmode=require"
    assert drills.database_of(dsn) == "rada"
    assert drills.database_of("postgresql://u@host/") == "postgres"


LIVE = "postgresql://rada_worker@db.internal:25060/rada"


def drill_settings(**kw) -> Settings:
    return Settings(db_admin_dsn="postgresql://doadmin@DB.internal:25060/defaultdb", db_worker_dsn=LIVE, **kw)


def test_without_a_drill_cluster_the_drill_knows_it_is_on_the_live_one():
    """DB-11: the outbox horizon is cluster-wide, so the drill must say when it holds live delivery."""
    assert drills.drill_target(drill_settings()) == ("postgresql://doadmin@DB.internal:25060/defaultdb", True)


def test_the_drill_cluster_setting_moves_the_drill_off_the_live_cluster():
    s = drill_settings(drill_admin_dsn="postgresql://doadmin@drill.internal:25060/defaultdb")
    assert drills.drill_target(s) == ("postgresql://doadmin@drill.internal:25060/defaultdb", False)


def test_the_command_line_target_wins_and_a_different_port_is_a_different_cluster():
    s = drill_settings(drill_admin_dsn="postgresql://doadmin@drill.internal:25060/defaultdb")
    assert drills.drill_target(s, "postgresql://postgres@db.internal:5432/postgres") == (
        "postgresql://postgres@db.internal:5432/postgres",
        False,
    )
    assert drills.same_server("postgresql://a@h/x", "postgresql://b@H:5432/y")


def test_a_live_cluster_drill_says_so_in_its_summary():
    m = drills.Manifest(created_at="t", database="rada", release="r", dump_file="d", dump_sha256="x", dump_bytes=1)
    assert "live cluster" in drills.DrillResult(True, "rada_drill_1", m, 0, False, {}, 1.0, True).summary()
    assert "live cluster" not in drills.DrillResult(True, "rada_drill_1", m, 0, False, {}, 1.0).summary()


def test_manifest_round_trips(tmp_path):
    m = drills.Manifest(
        "2026-10-16T00:30:00+00:00", "rada", "abc", "rada-x.dump", "00" * 32, 12, {"core.events": 3}, True
    )
    m.dump(tmp_path / "m.json")
    again = drills.Manifest.load(tmp_path / "m.json")
    assert again == m
    assert json.loads((tmp_path / "m.json").read_text())["counts_available"] is True


def test_newest_manifest_and_prune_local(tmp_path):
    old = tmp_path / "rada-20260101T000000Z.manifest.json"
    new = tmp_path / "rada-20260201T000000Z.manifest.json"
    stray = tmp_path / "notes.txt"
    for p in (old, new, stray):
        p.write_text("{}")
    ancient = time.time() - 10 * 86400
    os.utime(old, (ancient, ancient))
    os.utime(stray, (ancient, ancient))
    assert drills.newest_manifest(tmp_path) == new
    assert drills.prune_local(tmp_path, keep_days=2) == 1
    assert not old.exists() and new.exists() and stray.exists()
    assert drills.newest_manifest(tmp_path / "empty") is None


def test_pg_bin_finds_tools_or_explains(tmp_path):
    try:
        psql = drills.pg_bin("psql", Settings(backup_pg_bin=None))
    except RuntimeError:
        pytest.skip("no PostgreSQL client tools on this machine")
    assert Path(psql).exists()
    with pytest.raises(RuntimeError, match="RADA_BACKUP_PG_BIN"):
        drills.pg_bin("pg_no_such_tool", Settings(backup_pg_bin=tmp_path))


async def test_readiness_reports_unreachable_roles_quickly():
    dead = "postgresql://x@127.0.0.1:1/x"
    s = Settings(db_listener_dsn=dead, db_api_dsn=dead, db_worker_dsn=dead)
    t0 = time.monotonic()
    out = await drills.readiness(s)
    assert time.monotonic() - t0 < 20
    assert set(out) == {"listener", "api", "worker"}
    assert all(v["status"] == "fail" and v["checks"]["connect"]["ok"] is False for v in out.values())


RACE = ("does not exist", "terminating connection", "server closed the connection", "cache lookup failed")


async def test_backup_then_restore_drill_against_the_test_database(db_or_skip, tmp_path):
    try:
        drills.pg_bin("pg_dump")
        drills.pg_bin("pg_restore")
        drills.pg_bin("createdb")
    except RuntimeError as e:
        pytest.skip(str(e))
    admin = _dsn_for("postgres", db_or_skip)
    s = Settings(
        db_admin_dsn=admin,
        backup_dir=tmp_path,
        backup_remote=None,
        backup_age_recipient=None,
        healthchecks_ping_key=None,
    )
    os.environ.pop("RADA_DB_OWNER_DSN", None)
    try:
        result = await drills.backup(s, out_dir=tmp_path, label="drilltest", upload=False)
    except RuntimeError as e:
        # rada_test is shared by every session on this machine and each one's db_ready fixture drops and
        # recreates it, which kills a dump in progress. Production dumps a database nobody rebuilds.
        if any(marker in str(e) for marker in RACE):
            pytest.skip(f"another session rebuilt rada_test during the dump: {str(e)[:160]}")
        raise
    assert result.dump_path.exists() and result.manifest_path.exists() and result.uploaded is False
    assert result.manifest.database == TEST_DB and result.manifest.dump_bytes > 1000
    assert result.manifest.dump_sha256 == drills.sha256_of(result.dump_path)

    drill = await drills.restore_drill(s, in_dir=tmp_path, target_admin_dsn=admin, keep=True)
    assert drill.ok and drill.restore_errors == 0 and drill.database.startswith(drills.DRILL_PREFIX)
    assert drill.faults == ()
    if result.manifest.counts_available:
        assert drill.counts_checked and drill.mismatches == {}
    assert "restore drill ok" in drill.summary()

    # A restore that loses constraints still matches on row counts, so compare the catalogue too. Restoring as
    # the table owner drops foreign keys on force-RLS tables; this is the assertion that catches a regression.
    # The reference is the dump's own table of contents, not the live source: rada_test is shared and other
    # sessions migrate it while this test runs.
    # A restore that drops owners or privileges passes every other check, and leaves every security-definer
    # procedure running as the restoring admin, which bypasses RLS, with PUBLIC EXECUTE on internal procedures.
    try:
        restored = drills.with_database(admin, drill.database)
        wanted = toc_foreign_keys(result.dump_path)
        assert wanted, "the dump should declare foreign keys; the schema or the TOC parse is wrong"
        got = int(psql_value(restored, s, FK_COUNT))
        assert got == len(wanted), f"the dump declares {len(wanted)} foreign keys, the restored copy has {got}"
        assert psql_value(restored, s, NOT_OWNED_COUNT) == "0", "objects in the Rada schemas not owned by rada_owner"
        assert psql_value(restored, s, PUBLIC_EXECUTE_COUNT) == "0", "Rada functions that PUBLIC can execute"
    finally:
        drills.drop_database(admin, drill.database, s)
    assert drill.database not in drills.list_databases(admin, s), "the drill database is dropped afterwards"


FK_COUNT = """select count(*) from pg_constraint c join pg_namespace n on n.oid = c.connamespace
where c.contype = 'f' and n.nspname not in ('pg_catalog', 'information_schema', 'tap')"""
RADA_SCHEMAS = """('core', 'audit', 'identity', 'tenancy', 'devices', 'install', 'fleet', 'telemetry', 'trips',
'payments', 'alerts', 'billing', 'reports')"""
NOT_OWNED_COUNT = f"""select count(*) from (
select p.oid from pg_proc p join pg_namespace n on n.oid = p.pronamespace
where n.nspname in {RADA_SCHEMAS} and p.proowner <> 'rada_owner'::regrole
union all
select c.oid from pg_class c join pg_namespace n on n.oid = c.relnamespace
where n.nspname in {RADA_SCHEMAS} and c.relkind in ('r', 'p', 'v', 'm', 'S') and c.relowner <> 'rada_owner'::regrole
) x"""
PUBLIC_EXECUTE_COUNT = f"""select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
where n.nspname in {RADA_SCHEMAS} and has_function_privilege('public', p.oid, 'execute')"""


def toc_foreign_keys(dump_path: Path) -> list[str]:
    """The foreign keys the dump file itself declares, from `pg_restore --list`."""
    r = subprocess.run([drills.pg_bin("pg_restore"), "--list", str(dump_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return [line for line in r.stdout.splitlines() if "FK CONSTRAINT" in line]


def psql_value(dsn: str, s: Settings, sql: str) -> str:
    """Read with psql so no catalogue SQL lives in `rada/`. Replace with the row the database session's
    `core.restore_fingerprint()` will carry in the manifest."""
    r = drills.run_pg("psql", ["-X", "-At", "-c", sql], dsn, s)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


OWNER_FLAGS = {"--no-owner", "--no-privileges", "-O", "-x"}


async def test_the_backup_keeps_owners_and_privileges_in_the_dump(monkeypatch, tmp_path):
    seen = []

    def run(tool, args, dsn, s=None, **kw):
        seen.append((tool, args))
        Path(args[-1].removeprefix("--file=")).write_bytes(b"dump")
        return subprocess.CompletedProcess(args, 0, "", "")

    async def counts(dsn):
        return {"core.events": 1}

    monkeypatch.setattr(drills, "run_pg", run)
    monkeypatch.setattr(drills, "table_counts", counts)
    s = Settings(db_admin_dsn=LIVE, backup_remote=None, backup_age_recipient=None, healthchecks_ping_key=None)
    monkeypatch.delenv("RADA_DB_OWNER_DSN", raising=False)
    await drills.backup(s, out_dir=tmp_path, label="flags", upload=False)
    tool, args = seen[0]
    assert tool == "pg_dump" and "--format=custom" in args
    assert not OWNER_FLAGS & set(args), "a dump without owners or privileges restores with RLS off"


async def test_the_dump_runs_as_the_backup_role_and_the_counts_as_the_owner(monkeypatch, tmp_path):
    """FORCE RLS binds the owner, so pg_dump as the owner refuses alerts.alerts; only the owner may count rows."""
    owner, backup_role = "postgresql://rada_owner@127.0.0.1:5433/rada", "postgresql://rada_backup@127.0.0.1:5433/rada"
    seen, counted = [], []

    def run(tool, args, dsn, s=None, **kw):
        seen.append((tool, dsn))
        Path(next(a for a in args if a.startswith("--file=")).removeprefix("--file=")).write_bytes(b"dump")
        return subprocess.CompletedProcess(args, 0, "", "")

    async def counts(dsn):
        counted.append(dsn)
        return {"core.events": 1}

    monkeypatch.setattr(drills, "run_pg", run)
    monkeypatch.setattr(drills, "table_counts", counts)
    monkeypatch.setenv("RADA_DB_OWNER_DSN", owner)
    monkeypatch.setenv("RADA_DB_BACKUP_DSN", backup_role)
    s = Settings(db_admin_dsn=LIVE, backup_remote=None, backup_age_recipient=None, healthchecks_ping_key=None)
    await drills.backup(s, out_dir=tmp_path, label="role", upload=False)
    assert seen == [("pg_dump", backup_role), ("pg_dumpall", backup_role)]
    assert counted == [owner]


def drill_files(tmp_path: Path) -> None:
    dump = tmp_path / "rada-x.dump"
    dump.write_bytes(b"dump")
    drills.Manifest("t", "rada", "r", dump.name, drills.sha256_of(dump), 4, {"core.events": 1}, True).dump(
        tmp_path / "rada-x.manifest.json"
    )


@pytest.fixture
def fake_cluster(monkeypatch):
    seen = {"restore": [], "dropped": []}

    def run(tool, args, dsn, s=None, **kw):
        seen["restore"].append((tool, args))
        return subprocess.CompletedProcess(args, 0, "", "")

    async def counts(dsn):
        return {"core.events": 1}

    monkeypatch.setattr(drills, "run_pg", run)
    monkeypatch.setattr(drills, "table_counts", counts)
    monkeypatch.setattr(drills, "list_databases", lambda dsn, s=None: [])
    monkeypatch.setattr(drills, "create_database", lambda dsn, name, owner, s=None: None)
    monkeypatch.setattr(drills, "drop_database", lambda dsn, name, s=None: seen["dropped"].append(name))
    return seen


DRILL_SETTINGS = {"backup_remote": None, "healthchecks_ping_key": None}


async def test_the_restore_keeps_owners_and_privileges_and_checks_the_copy(fake_cluster, monkeypatch, tmp_path):
    checked = []

    async def faults(dsn):
        checked.append(dsn)
        return ()

    monkeypatch.setattr(drills, "restore_faults", faults)
    drill_files(tmp_path)
    drill = await drills.restore_drill(drill_settings(**DRILL_SETTINGS), in_dir=tmp_path)
    assert drill.ok and drill.faults == ()
    ((tool, args),) = fake_cluster["restore"]
    assert tool == "pg_restore" and not OWNER_FLAGS & set(args)
    assert checked == [drills.with_database("postgresql://doadmin@DB.internal:25060/defaultdb", drill.database)]
    assert fake_cluster["dropped"] == [drill.database]


async def test_a_copy_that_fails_a_database_check_fails_the_drill(fake_cluster, monkeypatch, tmp_path):
    """The nightly drill must catch what db's H1 measured: a copy whose procedures belong to the restoring admin
    restores with 0 errors and every row count right."""
    fault = "core.assert_rada_owned: 340 objects in the Rada schemas are not owned by rada_owner"

    async def faults(dsn):
        return (fault,)

    monkeypatch.setattr(drills, "restore_faults", faults)
    drill_files(tmp_path)
    with pytest.raises(RuntimeError, match=re.escape(f"restore drill FAILED: {fault}")):
        await drills.restore_drill(drill_settings(**DRILL_SETTINGS), in_dir=tmp_path)
    assert len(fake_cluster["dropped"]) == 1, "the failed copy is still dropped"


async def test_the_database_checks_pass_on_a_migrated_database_and_fail_closed_where_they_are_missing(db_or_skip):
    admin = _dsn_for("postgres", db_or_skip)
    assert await drills.restore_faults(admin) == ()
    missing = await drills.restore_faults(drills.with_database(admin, "postgres"))
    assert [fault.split(": ", 1)[0] for fault in missing] == list(drills.RESTORE_CHECKS)


def test_the_roles_dump_needs_no_superuser_so_a_managed_cluster_admin_can_take_it(monkeypatch, tmp_path):
    seen = []

    def run(tool, args, dsn, s=None, **kw):
        seen.append((tool, args))
        Path(args[-1].removeprefix("--file=")).write_text("create role rada_api;\n", encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(drills, "run_pg", run)
    path = drills.dump_roles(tmp_path / "roles.sql", "postgresql://doadmin@db.example:25060/rada")
    assert path == tmp_path / "roles.sql"
    assert seen == [("pg_dumpall", ["--roles-only", "--no-role-passwords", f"--file={path}"])]


def photo_store(root: Path) -> dict[str, bytes]:
    photos = {"installs/j1/before.jpg": b"before-photo", "installs/j1/after.jpg": b"after-photo-bytes"}
    for key, data in photos.items():
        (root / key).parent.mkdir(parents=True, exist_ok=True)
        (root / key).write_bytes(data)
    (root / ".probe-1a2b3c4d").write_bytes(b"probe")
    (root / "installs/j1/.after.jpg.0011223344556677.part").write_bytes(b"half")
    with contextlib.suppress(OSError):
        os.symlink(root / "installs/j1/before.jpg", root / "installs/link.jpg")
    return photos


def photo_settings(**kw) -> Settings:
    base = {"db_admin_dsn": LIVE, "backup_remote": None, "backup_age_recipient": None, "healthchecks_ping_key": None}
    return Settings(**{**base, **kw})


def fake_pg(monkeypatch) -> None:
    def run(tool, args, dsn, s=None, **kw):
        Path(next(a for a in args if a.startswith("--file=")).removeprefix("--file=")).write_bytes(b"dump")
        return subprocess.CompletedProcess(args, 0, "", "")

    async def counts(dsn):
        return {"core.events": 1}

    monkeypatch.setattr(drills, "run_pg", run)
    monkeypatch.setattr(drills, "table_counts", counts)


def test_the_photo_archive_packs_regular_files_only(tmp_path):
    """Health probes, half-written uploads and symlinks are not photos; a symlink is never followed out."""
    store = tmp_path / "objects"
    photos = photo_store(store)
    archive = drills.archive_objects(tmp_path / "rada-x.objects.tar", photo_settings(object_dir=store))
    assert archive is not None
    assert (archive.count, archive.bytes) == (2, sum(len(d) for d in photos.values()))
    assert archive.sha256 == drills.sha256_of(archive.path)
    with tarfile.open(archive.path) as tar:
        assert sorted(m.name for m in tar) == sorted(photos)
        assert all(tar.extractfile(k).read() == d for k, d in photos.items())


def test_a_memory_store_has_no_photo_archive(tmp_path):
    out = tmp_path / "rada-x.objects.tar"
    assert drills.archive_objects(out, photo_settings(object_store="memory", object_dir=tmp_path)) is None
    assert not out.exists()


async def test_a_missing_photo_store_keeps_the_database_backup(monkeypatch, tmp_path):
    fake_pg(monkeypatch)
    s = photo_settings(object_dir=tmp_path / "missing")
    result = await drills.backup(s, out_dir=tmp_path / "out", label="nophotos", upload=False)
    assert result.dump_path.exists()
    assert (result.manifest.objects_file, result.manifest.objects_count) == ("", 0)
    assert not list((tmp_path / "out").glob("*.objects.tar*"))


async def test_the_photo_archive_is_encrypted_and_uploaded_with_the_dump(monkeypatch, tmp_path):
    fake_pg(monkeypatch)
    store = tmp_path / "objects"
    photo_store(store)
    copied = []

    def encrypt(path, recipient):
        out = path.with_suffix(path.suffix + ".age")
        path.rename(out)
        return out

    def rclone(*args):
        if args[0] == "copy":
            copied.append(Path(args[1]).name)

    monkeypatch.setattr(drills, "_age_encrypt", encrypt)
    monkeypatch.setattr(drills, "_rclone", rclone)
    s = photo_settings(object_dir=store, backup_remote="spaces:rada-backups", backup_age_recipient="age1test")
    result = await drills.backup(s, out_dir=tmp_path / "out", label="20261123T003000Z")
    assert result.uploaded and result.manifest.objects_count == 2
    assert "rada-20261123T003000Z.objects.tar.age" in copied
    assert all(name.endswith(".age") for name in copied), "nothing leaves the host unencrypted"
    assert not list((tmp_path / "out").glob("*.objects.tar")), "no plain photo archive is left behind"


def test_a_manifest_from_before_photo_archives_still_loads(tmp_path):
    old = {
        "created_at": "t",
        "database": "rada",
        "release": "r",
        "dump_file": "rada-x.dump",
        "dump_sha256": "00",
        "dump_bytes": 4,
        "counts": {},
        "counts_available": False,
        "roles_file": "",
    }
    (tmp_path / "m.json").write_text(json.dumps(old))
    assert drills.Manifest.load(tmp_path / "m.json").objects_file == ""


async def drill_with_photos(tmp_path: Path, **overrides) -> drills.DrillResult:
    drill_files(tmp_path)
    archive = drills.archive_objects(tmp_path / "rada-x.objects.tar", photo_settings(object_dir=tmp_path / "store"))
    manifest_path = tmp_path / "rada-x.manifest.json"
    m = drills.Manifest.load(manifest_path)
    m.objects_file, m.objects_sha256, m.objects_count = archive.path.name, archive.sha256, archive.count
    for k, v in overrides.items():
        setattr(m, k, v)
    m.dump(manifest_path)
    return await drills.restore_drill(drill_settings(**DRILL_SETTINGS), in_dir=tmp_path)


async def test_the_drill_checks_the_photo_archive_against_the_manifest(fake_cluster, monkeypatch, tmp_path):
    async def faults(dsn):
        return ()

    monkeypatch.setattr(drills, "restore_faults", faults)
    photo_store(tmp_path / "store")
    drill = await drill_with_photos(tmp_path)
    assert drill.ok and "2 photos match" in drill.summary()
    with pytest.raises(RuntimeError, match="photo archive: manifest 3 photos, archive 2"):
        await drill_with_photos(tmp_path, objects_count=3)
    (tmp_path / "rada-x.objects.tar").unlink()
    with pytest.raises(RuntimeError, match=re.escape("photo archive rada-x.objects.tar not found")):
        await drills.restore_drill(drill_settings(**DRILL_SETTINGS), in_dir=tmp_path)
