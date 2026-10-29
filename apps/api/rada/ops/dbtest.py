import os
import re
import shutil
import subprocess
from pathlib import Path

NOT_OK = re.compile(r"^not ok\b", re.MULTILINE)
PLAN = re.compile(r"^1\.\.(\d+)$", re.MULTILINE)
OK = re.compile(r"^ok\b", re.MULTILINE)


def find_psql() -> str:
    for cand in (os.environ.get("RADA_PSQL"), shutil.which("psql"), r"C:\Program Files\PostgreSQL\16\bin\psql.exe"):
        if cand and Path(cand).exists():
            return cand
    raise RuntimeError("psql not found; set RADA_PSQL")


def run_psql(psql: str, dsn: str, args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [psql, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-At", *args, dsn],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def ensure_pgtap(psql: str, dsn: str, db_dir: Path, log=print):
    probe = run_psql(psql, dsn, ["-c", "select 1 from pg_namespace where nspname='tap'"])
    if not (probe.returncode == 0 and probe.stdout.strip() == "1"):
        lib = db_dir / "tests" / "lib" / "pgtap.sql"
        r = run_psql(
            psql, dsn, ["-c", "create schema if not exists tap; set search_path = tap, public;", "-f", str(lib)]
        )
        if r.returncode != 0:
            raise RuntimeError("loading pgTAP failed:\n" + r.stderr)
        r = run_psql(
            psql,
            dsn,
            ["-c", "grant usage on schema tap to public; grant execute on all functions in schema tap to public;"],
        )
        if r.returncode != 0:
            raise RuntimeError("granting pgTAP failed: " + r.stderr)
        log("loaded pgTAP into schema tap")
    helpers = db_dir / "tests" / "lib" / "helpers.sql"
    if helpers.exists():
        r = run_psql(psql, dsn, ["-f", str(helpers)])
        if r.returncode != 0:
            raise RuntimeError("loading test helpers failed:\n" + r.stderr)


def test_files(db_dir: Path) -> list[Path]:
    return sorted(p for p in (db_dir / "tests").rglob("*.sql") if "lib" not in p.relative_to(db_dir / "tests").parts)


def run_file(psql: str, dsn: str, path: Path) -> tuple[bool, str]:
    prelude = "set search_path = tap, public;\nbegin;\n"
    body = path.read_text(encoding="utf-8")
    r = run_psql(psql, dsn, [], stdin=prelude + body + "\nrollback;\n")
    out = r.stdout + r.stderr
    planned = PLAN.search(out)
    ran = len(OK.findall(out)) + len(NOT_OK.findall(out))
    passed = r.returncode == 0 and not NOT_OK.search(out) and planned is not None and int(planned.group(1)) == ran
    return passed, out


def run_all(dsn: str, db_dir: Path, log=print) -> int:
    psql = find_psql()
    ensure_pgtap(psql, dsn, db_dir, log)
    failed = 0
    for f in test_files(db_dir):
        ok, out = run_file(psql, dsn, f)
        rel = f.relative_to(db_dir).as_posix()
        if ok:
            log(f"ok   {rel}")
        else:
            failed += 1
            log(f"FAIL {rel}\n{out}")
    log(f"{len(test_files(db_dir)) - failed} passed, {failed} failed")
    return 1 if failed else 0
