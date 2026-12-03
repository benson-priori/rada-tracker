import argparse
import asyncio
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from rada.core.settings import ROOT, settings
from rada.ops import canary as canary_mod, drills, env_check, sms_budget
from rada.ops.observability import configure

Handler = Callable[[argparse.Namespace], int]
LOCK_INPUTS = ("pyproject.toml", "../../deploy/build-requirements.in")
LOCK_FILE = "requirements.lock"


def uv_executable() -> str:
    for cand in (
        shutil.which("uv"),
        str(Path(sys.executable).with_name("uv.exe")),
        str(Path(sys.executable).with_name("uv")),
    ):
        if cand and Path(cand).exists():
            return cand
    raise RuntimeError('uv not found; pip install -e ".[ops]"')


def lock_command(output: str) -> list[str]:
    inputs = [i for i in LOCK_INPUTS if (ROOT / i).exists()]
    return [
        uv_executable(),
        "pip",
        "compile",
        *inputs,
        "--universal",
        "--generate-hashes",
        "--python-version",
        "3.13",
        "--quiet",
        "-o",
        output,
    ]


def strip_header(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.startswith("#"))


def cmd_ops_lock(args: argparse.Namespace) -> int:
    target = ROOT / LOCK_FILE
    if args.check:
        tmp = ROOT / (LOCK_FILE + ".check")
        try:
            subprocess.run(lock_command(str(tmp)), cwd=ROOT, check=True)
            same = target.exists() and strip_header(tmp.read_text(encoding="utf-8")) == strip_header(
                target.read_text(encoding="utf-8")
            )
        finally:
            tmp.unlink(missing_ok=True)
        print("requirements.lock is current" if same else "requirements.lock is stale: run radactl ops lock")
        return 0 if same else 1
    subprocess.run(lock_command(str(target)), cwd=ROOT, check=True)
    print(f"wrote {target}")
    return 0


def cmd_ops_readyz(args: argparse.Namespace) -> int:
    configure("ops-readyz")
    out = asyncio.run(drills.readiness())
    print(json.dumps(out, indent=2))
    return 0 if all(v["status"] == "ok" for v in out.values()) else 1


def cmd_ops_backup(args: argparse.Namespace) -> int:
    configure("ops-backup")
    result = asyncio.run(drills.backup(out_dir=args.dir, label=args.label, upload=not args.no_upload))
    print(
        f"{result.dump_path} ({result.manifest.dump_bytes} bytes, "
        f"{len(result.manifest.counts)} relations counted, uploaded={result.uploaded})"
    )
    return 0


def cmd_ops_restore_drill(args: argparse.Namespace) -> int:
    configure("ops-restore-drill")
    try:
        result = asyncio.run(
            drills.restore_drill(
                in_dir=args.dir,
                target_admin_dsn=args.target_admin_dsn,
                keep=args.keep,
                restore_role=args.restore_role,
            )
        )
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(result.summary())
    return 0


def cmd_ops_sms_budget(args: argparse.Namespace) -> int:
    configure("ops-sms-budget")
    try:
        share = asyncio.run(sms_budget.check())
    except Exception as e:
        print(f"sms budget unreadable: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print(share.summary())
    return 2 if share.paging else 0


def cmd_ops_env_check(args: argparse.Namespace) -> int:
    faults = env_check.check_file(args.file)
    for fault in faults:
        print(f"FAIL {fault}")
    print(f"{args.file}: {len(faults)} problem(s)" if faults else f"{args.file}: ok")
    return 1 if faults else 0


CANARY_OFF = 1


def cmd_canary_check(args: argparse.Namespace) -> int:
    """The unit's ExecCondition. systemd skips the unit, without marking it failed, on an exit from 1 to 254, so an
    unset RADA_CANARY_IMEI means off, as env.example says. A set but wrong IMEI passes here and fails `canary run`."""
    if not settings().canary_imei:
        print("canary off: RADA_CANARY_IMEI is not set")
        return CANARY_OFF
    return 0


def cmd_canary_run(args: argparse.Namespace) -> int:
    configure("canary")
    c = canary_mod.Canary(imei=args.imei, host=args.host, port=args.port, budget=args.budget)
    try:
        result = asyncio.run(c.run())
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(result.summary())
    return 0


def add_ops_commands(sub: argparse._SubParsersAction) -> dict[tuple[str, str], Handler]:
    ops = sub.add_parser("ops", help="operations: readiness, backups, restore drill, env file check, lockfile")
    opss = ops.add_subparsers(dest="action", required=True)
    opss.add_parser("readyz", help="readiness of the database with each process role, as JSON")
    bk = opss.add_parser("backup", help="pg_dump and photo archive with manifest; encrypt and upload when configured")
    bk.add_argument("--dir", type=Path, default=None, help="output directory (default RADA_BACKUP_DIR)")
    bk.add_argument("--label", default=None, help="file label instead of the UTC timestamp")
    bk.add_argument("--no-upload", action="store_true", help="skip rclone even when RADA_BACKUP_REMOTE is set")
    rd = opss.add_parser(
        "restore-drill", help="restore the newest dump into a throwaway database and compare row counts"
    )
    rd.add_argument(
        "--dir", type=Path, default=None, help="directory holding dumps and manifests (default RADA_BACKUP_DIR)"
    )
    rd.add_argument(
        "--target-admin-dsn", default=None, help="admin DSN of the server to restore into (default RADA_DB_ADMIN_DSN)"
    )
    rd.add_argument("--keep", action="store_true", help="keep the drill database for inspection")
    rd.add_argument(
        "--restore-role",
        default=None,
        help="pg_restore --role; leave unset unless the role holds BYPASSRLS (the owner cannot validate "
        "foreign keys on force-RLS tables)",
    )
    opss.add_parser(
        "sms-budget", help="OTP's share of today's SMS budget as rada_worker; ping sms-budget; exit 2 at 50 %%"
    )
    ec = opss.add_parser(
        "env-check", help="name each malformed, unknown, missing or invalid key in the env file, never its value"
    )
    ec.add_argument("--file", type=Path, default=env_check.ENV_FILE, help="the env file (default /etc/rada/env)")
    lk = opss.add_parser("lock", help="regenerate requirements.lock with uv (universal, hashed)")
    lk.add_argument("--check", action="store_true", help="exit 1 when the lockfile is stale")
    can = sub.add_parser("canary", help="synthetic tracker through the listener; its payment never runs in production")
    cans = can.add_subparsers(dest="action", required=True)
    cans.add_parser("check", help="exit 0 when RADA_CANARY_IMEI is set, 1 when the canary is off (systemd skips it)")
    run = cans.add_parser("run", help="run the canary once; exit 1 on failure")
    run.add_argument("--imei", default=None)
    run.add_argument("--host", default=None)
    run.add_argument("--port", type=int, default=None)
    run.add_argument("--budget", type=float, default=None, help="seconds for the whole run")
    return {
        ("ops", "readyz"): cmd_ops_readyz,
        ("ops", "backup"): cmd_ops_backup,
        ("ops", "restore-drill"): cmd_ops_restore_drill,
        ("ops", "lock"): cmd_ops_lock,
        ("ops", "sms-budget"): cmd_ops_sms_budget,
        ("ops", "env-check"): cmd_ops_env_check,
        ("canary", "check"): cmd_canary_check,
        ("canary", "run"): cmd_canary_run,
    }
