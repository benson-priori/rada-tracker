"""Load test for telemetry.ingest_batch.

Drives the procedure as rada_listener with many devices at once and reports latency percentiles and
throughput. Local only: it creates a tenant and devices in the target database as the owner.

    cd apps/api
    python db/load/ingest_batch.py --db rada_test --devices 500 --batches 20 --records 3 --concurrency 50

Acceptance target: p95 under 50 ms per batch at a listener-sized pool (--concurrency 8); the exit code
reports that. The target production rate is 50 batches per second (500 devices, one record every 10 s);
this script is unpaced, so --concurrency 50 measures saturation, not the procedure.

Recorded 2026-10-16, local Windows PostgreSQL 16, 500 devices, 3 records per batch:
  concurrency 1:  236 batches/s, p50 4.2 ms, p95 5.2 ms, p99 6.1 ms
  concurrency 8:  537 batches/s, p50 12.7 ms, p95 25.6 ms, p99 40.4 ms
  concurrency 50: 565 batches/s, p50 73.0 ms, p95 136.9 ms, p99 245.0 ms
"""

import argparse
import asyncio
import json
import random
import statistics
import time
from datetime import datetime, timedelta, timezone

import asyncpg

from rada.core.settings import Settings


def luhn_imei(prefix14: str) -> str:
    for d in "0123456789":
        imei = prefix14 + d
        total = 0
        for i, ch in enumerate(reversed(imei)):
            n = int(ch)
            if i % 2:
                n = n * 2 - 9 if n > 4 else n * 2
            total += n
        if total % 10 == 0:
            return imei
    raise ValueError(prefix14)


def record(at: datetime, ignition: int) -> dict:
    return {
        "time": at.isoformat(), "priority": 0, "lon": 36.8 + random.random() / 100,
        "lat": -1.3 + random.random() / 100, "alt": 1650, "angle": random.randint(0, 359),
        "sats": 9, "speed": random.randint(0, 80), "event_io": 0,
        "io": {"239": ignition, "240": 1, "66": 12450, "21": 4, "16": random.randint(0, 10**6)},
    }


async def prepare(admin_dsn: str, devices: int) -> list[str]:
    con = await asyncpg.connect(admin_dsn)
    try:
        await con.execute("set role rada_owner")
        await con.execute("select set_config('app.bypass_rls', 'on', false)")
        tenant = await con.fetchval(
            "insert into tenancy.tenants(kind, name) values ('sacco', 'load test') returning id")
        imeis = [luhn_imei(f"3599{n:010d}") for n in range(devices)]
        await con.executemany(
            "insert into devices.devices(imei, model, status, tenant_id, plate) values ($1, 'FMB140', 'assigned', $2, $3) "
            "on conflict (imei) do nothing",
            [(imei, tenant, f"LOAD {n:04d}") for n, imei in enumerate(imeis)])
        await con.execute("select telemetry.job_ensure_partitions(3)")
        return imeis
    finally:
        await con.close()


async def worker(pool: asyncpg.Pool, imei: str, batches: int, records: int, latencies: list[float], counts: dict):
    now = datetime.now(timezone.utc)
    t = now - timedelta(seconds=batches * records * 10)
    ignition = 0
    for _ in range(batches):
        recs = []
        for _ in range(records):
            if random.random() < 0.05:
                ignition ^= 1
            recs.append(record(t, ignition))
            t += timedelta(seconds=10)
        raw = bytes([0x08, len(recs)]) + bytes(40 * len(recs))
        started = time.perf_counter()
        async with pool.acquire() as con:
            row = await con.fetchrow(
                "select * from telemetry.ingest_batch($1, $2, $3, $4)", imei, "load:1", raw, json.dumps(recs))
        latencies.append((time.perf_counter() - started) * 1000)
        counts["inserted"] += row["inserted"]
        counts["duplicates"] += row["duplicates"]
        counts["rejected"] += row["rejected"]


async def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--db", default="rada_test")
    p.add_argument("--devices", type=int, default=500)
    p.add_argument("--batches", type=int, default=20, help="batches per device")
    p.add_argument("--records", type=int, default=3, help="records per batch")
    p.add_argument("--concurrency", type=int, default=8)
    args = p.parse_args()
    s = Settings(db_name=args.db)
    hostport = s.db_admin_dsn.split("@")[-1].split("/")[0]
    admin_dsn = f"{s.db_admin_dsn.rpartition('/')[0]}/{args.db}"
    listener_dsn = f"postgresql://rada_listener@{hostport}/{args.db}"
    imeis = await prepare(admin_dsn, args.devices)
    pool = await asyncpg.create_pool(listener_dsn, min_size=args.concurrency, max_size=args.concurrency)
    latencies: list[float] = []
    counts = {"inserted": 0, "duplicates": 0, "rejected": 0}
    sem = asyncio.Semaphore(args.concurrency)

    async def guarded(imei):
        async with sem:
            await worker(pool, imei, args.batches, args.records, latencies, counts)

    started = time.perf_counter()
    await asyncio.gather(*(guarded(i) for i in imeis))
    elapsed = time.perf_counter() - started
    await pool.close()
    latencies.sort()
    q = statistics.quantiles(latencies, n=100)
    total = len(latencies)
    print(f"devices={args.devices} batches/device={args.batches} records/batch={args.records} concurrency={args.concurrency}")
    print(f"batches={total} rows={counts} elapsed={elapsed:.1f}s batches/s={total / elapsed:.0f} rows/s={counts['inserted'] / elapsed:.0f}")
    print(f"latency ms: p50={q[49]:.1f} p95={q[94]:.1f} p99={q[98]:.1f} max={latencies[-1]:.1f}")
    return 0 if q[94] < 50 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
