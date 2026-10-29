import argparse
import asyncio
import sys
from collections.abc import Awaitable, Callable

from rada.adapters import breach, geocoder, payments, push, sms, totp
from rada.adapters.errors import AdapterError, HealthResult
from rada.adapters.geocoder.pg_store import PgPlaceStore
from rada.adapters.sms.pg_meter import PgCostMeter
from rada.adapters.startup import Checkable, check_all
from rada.core.db import Db
from rada.core.settings import Settings, settings

Connect = Callable[[Settings, float], Awaitable[Db]]


async def connect_worker(s: Settings, timeout: float) -> Db:
    return await Db.connect(s.db_worker_dsn, min_size=1, max_size=1, connect_timeout_s=timeout)


def selected_adapters(s: Settings, db: Db | None = None) -> list[Checkable]:
    """Every adapter the processes compose; with a database, the durable meter and place store as well."""
    adapters: list[Checkable] = [
        sms.select(s, health_only=True),
        *payments.select(s).values(),
        geocoder.select(s, store=PgPlaceStore(db) if db is not None else None),
        push.select(s),
    ]
    verifier = totp.select(s)
    if hasattr(verifier, "healthcheck"):
        adapters.append(verifier)
    adapters.append(breach.select(s))
    if db is not None:
        adapters.append(PgCostMeter(db))
    return adapters


async def run_checks(
    s: Settings, timeout: float = 10.0, *, connect: Connect | None = connect_worker
) -> list[HealthResult]:
    if connect is None:
        return await check_all(selected_adapters(s), timeout)
    try:
        db = await connect(s, timeout)
    except Exception as e:
        unreachable = HealthResult(False, "database", f"worker database unreachable: {type(e).__name__}")
        return [*await check_all(selected_adapters(s), timeout), unreachable]
    try:
        return await check_all(selected_adapters(s, db), timeout)
    finally:
        await db.close()


def format_result(result: HealthResult) -> str:
    state = "ok  " if result.ok else "FAIL"
    latency = f"{result.latency_ms} ms" if result.latency_ms is not None else "-"
    return f"{state} {result.adapter:<14} {latency:>8}  {result.detail}"


def cmd_adapters_check(args: argparse.Namespace) -> int:
    connect = connect_worker if getattr(args, "database", True) else None
    try:
        results = asyncio.run(run_checks(settings(), args.timeout, connect=connect))
    except AdapterError as e:
        print(f"FAIL selection      {e.code}: {e}", file=sys.stderr)
        return 1
    for result in results:
        print(format_result(result))
    return 0 if all(r.ok for r in results) else 1


def add_adapter_commands(sub) -> dict[tuple[str, str], Callable[[argparse.Namespace], int]]:
    parser = sub.add_parser("adapters", help="external adapters: SMS, payments, geocoder, push, TOTP, breach check")
    actions = parser.add_subparsers(dest="action", required=True)
    check = actions.add_parser("check", help="run healthcheck() on every selected adapter; exit 1 if any is unhealthy")
    check.add_argument("--timeout", type=float, default=10.0, help="seconds allowed per adapter")
    check.add_argument(
        "--no-database",
        dest="database",
        action="store_false",
        help="skip the SMS budget and the place cache, which need the worker database",
    )
    return {("adapters", "check"): cmd_adapters_check}
