import argparse
import asyncio
import sys
from pathlib import Path

from rada.adapters.cli import add_adapter_commands
from rada.core.errors import RadaError
from rada.core.settings import Settings, settings
from rada.devices.cli import add_device_commands
from rada.ops import dbtest, migrate as m
from rada.ops.legacy_cli import add_legacy_commands
from rada.ops.ops_cli import add_ops_commands
from rada.ops.staff_cli import add_staff_commands
from rada.ops.trips_cli import add_trips_commands
from rada.ops.zones_cli import add_zones_commands


def admin_dsn_for_db(s):
    base, _, _ = s.db_admin_dsn.rpartition("/")
    return f"{base}/{s.db_name}"


def cmd_db_init(args):
    s = settings()
    asyncio.run(m.init_database(s.db_admin_dsn, s.db_name))
    return 0


def reset_guard(s: Settings) -> dict:
    return {"dev_port": s.db_reset_port, "allow_other_port": s.allow_db_reset}


def db_tree(s: Settings) -> Path:
    """The default db_dir exists only in a source checkout; a release's venv must be pointed at its tree with
    RADA_DB_DIR, or lint and migrate would pass having read nothing."""
    if not any((s.db_dir / "migrations").glob("*.sql")):
        raise RuntimeError(f"{s.db_dir}/migrations holds no .sql file; set RADA_DB_DIR to the release's apps/api/db")
    return s.db_dir


def cmd_db_reset(args):
    s = settings()
    tree = db_tree(s)
    asyncio.run(m.drop_database(s.db_admin_dsn, s.db_name, **reset_guard(s)))
    asyncio.run(m.init_database(s.db_admin_dsn, s.db_name))
    asyncio.run(m.migrate(admin_dsn_for_db(s), tree))
    return 0


def cmd_db_test(args):
    s = Settings(db_name=args.db_name)
    tree = db_tree(s)
    base = s.db_admin_dsn.rpartition("/")[0]
    asyncio.run(m.drop_database(s.db_admin_dsn, s.db_name, **reset_guard(s)))
    asyncio.run(m.init_database(s.db_admin_dsn, s.db_name, log=lambda *_: None))
    asyncio.run(m.migrate(f"{base}/{s.db_name}", tree, log=lambda *_: None))
    return dbtest.run_all(f"{base}/{s.db_name}", tree)


def cmd_db_lint(args):
    tree = db_tree(settings())
    files = [f for _, f in m.migrations(tree)] + m.repeatables(tree)
    bad = m.check_dynamic_sql(files)
    for rel in bad:
        print(f"dynamic SQL without a review line: {rel}", file=sys.stderr)
    order = m.check_sql_order(files)
    for line in order:
        print(f"sql function created before its callee: {line}", file=sys.stderr)
    print(f"{len(files)} sql files checked, {len(bad)} with unreviewed dynamic SQL, {len(order)} out of order")
    return 1 if bad or order else 0


def cmd_listener_run(args):
    from rada.ops.processes import listener_main

    listener_main()
    return 0


def cmd_worker_run(args):
    from rada.ops.processes import worker_main

    worker_main()
    return 0


def cmd_api_run(args):
    from rada.ops.processes import api_main

    api_main()
    return 0


def cmd_api_openapi(args):
    from rada.api.openapi import DOCUMENT, write

    print(write(args.out or DOCUMENT))
    return 0


def cmd_db_migrate(args):
    s = settings()
    tree = db_tree(s)
    asyncio.run(m.migrate(admin_dsn_for_db(s), tree))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="radactl", description="Operate the Rada platform")
    sub = p.add_subparsers(dest="group", required=True)
    ops_handlers = add_ops_commands(sub)
    adapter_handlers = add_adapter_commands(sub)
    db = sub.add_parser("db", help="database bootstrap and migrations")
    dbs = db.add_subparsers(dest="action", required=True)
    dbs.add_parser("init", help="create roles and the database (needs an admin DSN)")
    dbs.add_parser("migrate", help="apply schema migrations and repeatable procedures")
    dbs.add_parser("reset", help="LOCAL ONLY: drop, recreate and migrate the database")
    tst = dbs.add_parser("test", help="LOCAL ONLY: rebuild a test database and run db/tests with pgTAP")
    tst.add_argument("--db-name", default="rada_dbtest")
    dbs.add_parser("lint", help="fail if any sql file uses dynamic SQL without a review line")
    lst = sub.add_parser("listener", help="the tracker listener process")
    lsts = lst.add_subparsers(dest="action", required=True)
    lsts.add_parser("run", help="serve TCP for Teltonika trackers using the rada_listener role")
    wrk = sub.add_parser("worker", help="the background worker process")
    wrks = wrk.add_subparsers(dest="action", required=True)
    wrks.add_parser("run", help="run the scheduled jobs, the notification sender and the outbox consumers")
    api = sub.add_parser("api", help="the HTTP API process")
    apis = api.add_subparsers(dest="action", required=True)
    apis.add_parser("run", help="serve the HTTP API behind Caddy using the rada_api role")
    oapi = apis.add_parser("openapi", help="write the OpenAPI document the frontend generates its types from")
    oapi.add_argument("--out", type=Path, help="default: apps/frontend/packages/api-client/openapi.json")
    handlers = {
        ("db", "init"): cmd_db_init,
        ("db", "migrate"): cmd_db_migrate,
        ("db", "reset"): cmd_db_reset,
        ("db", "test"): cmd_db_test,
        ("db", "lint"): cmd_db_lint,
        ("listener", "run"): cmd_listener_run,
        ("worker", "run"): cmd_worker_run,
        ("api", "run"): cmd_api_run,
        ("api", "openapi"): cmd_api_openapi,
        **ops_handlers,
        **adapter_handlers,
    }
    add_device_commands(sub, handlers)
    add_staff_commands(sub, handlers)
    add_legacy_commands(sub, handlers)
    add_zones_commands(sub, handlers)
    add_trips_commands(sub, handlers)
    args = p.parse_args(argv)
    try:
        return handlers[(args.group, args.action)](args)
    except (RuntimeError, ValueError, RadaError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
