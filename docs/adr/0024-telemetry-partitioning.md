# ADR-0024: Telemetry storage, partitioning and retention

## Status

Accepted, 2026-10-16. The hand-off asked for this record as 0015; that number was taken by the adapters
track (port conventions) before this file existed, so it is 0024.

## Context

Positions are the hot path: the target is 500 vehicles at one record every 10 seconds, ingested in small
batches with a p95 under 50 ms per batch, kept for 13 months, and read back per device in time order by
the trip engine. Raw packets must be kept for forensic replay but are large. The database is a single
managed PostgreSQL 16 instance.

## Decision

- `telemetry.positions` is range-partitioned monthly on `time` (UTC months, partitions named
  `positions_YYYYMM`), with one unique index `(imei, time, lat, lon, io_hash)` that is both the dedupe
  key for `on conflict do nothing` and the access path for `positions_since` (leading columns
  `imei, time`). No second index on the hot path. `io_hash` is `md5(io::text)` stored as `uuid`
  (16 bytes); `io` itself stays `jsonb` keyed by Teltonika IO id.
- `telemetry.raw_packets` is partitioned monthly on `received_at`, append-only (trigger), with a
  shorter retention (default 3 months) than positions (default 13).
- Both parents have a DEFAULT partition so ingest never fails for a month without a partition;
  `telemetry.job_ensure_partitions` (worker, daily, and `db/post_migrate.sql`) creates the current month
  plus three ahead and refuses to create a month whose rows already sit in the default partition
  (`RD409 default_partition_not_empty`, runbook `docs/runbooks/db-partition-maintenance.md`).
  `telemetry.partition_status` reports headroom and stray rows for alerting.
- `telemetry.job_apply_retention` detaches and drops whole-month partitions older than the window
  (brief ACCESS EXCLUSIVE lock on the parent at 03:00) and deletes `device_events` by time.
- `telemetry.device_events` (ignition edges, clock flags) and `telemetry.latest` (one row per device)
  are plain tables with `tenant_id`, under RLS.
- `tenant_id` is denormalised onto positions, events and latest at ingest time from the device row, so
  history stays with the tenant that owned the device when the row was written and RLS needs no join.
- No foreign key from positions to devices: `ingest_batch` verifies the device once per batch and the
  per-row check would cost an index probe per record on the hot path.
- Partition DDL is the only dynamic SQL in the module; identifiers come from `to_char(month, 'YYYYMM')`
  and a fixed parent name, never from a parameter.

## Alternatives considered

- Weekly partitions: finer retention and smaller indexes, but 4x the partitions and the plan prunes by
  `time` either way. Monthly keeps the catalogue small; switching is one interval in the job.
- TimescaleDB: not available on the managed cluster today; revisit above roughly 1000 vehicles.
- A separate `(imei, time)` index: redundant with the unique index's prefix and doubles write cost.
- Pre-creating partitions in migrations instead of a job: no dynamic SQL, but someone must remember to add
  a migration before the horizon ends; the default partition plus the job plus the status function fails
  safer.
- Storing lat and lon as integer micro-degrees: exact dedupe, 8 bytes less per row, but every reader
  must divide; kept doubles since the same input always yields the same double.

## Consequences

Storage at the target load is about 130 million position rows a month; at roughly 250 bytes per row plus
index that is tens of gigabytes a month, so the 13-month default must be revisited against the chosen
instance size before 500 vehicles are live (the keep window is a job parameter). Retention and partition
creation are worker jobs that must be scheduled and alerted on (`partition_status.months_ahead < 2` or
`default_rows > 0`). Rows written as quarantined stay quarantined after staff clear the device.

## Load evidence

`apps/api/db/load/ingest_batch.py` drives `telemetry.ingest_batch` as `rada_listener` with 500 devices,
3 records per batch, unpaced, on the local Windows PostgreSQL 16 instance (not the managed cluster),
2026-10-16:

| concurrency | batches/s | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|
| 1 (procedure cost) | 236 | 4.2 | 5.2 | 6.1 |
| 8 (listener-like pool) | 537 | 12.7 | 25.6 | 40.4 |
| 50 (saturation) | 565 | 73.0 | 136.9 | 245.0 |

The target load is 50 batches per second (500 vehicles, one record every 10 s); the instance sustains
about ten times that, and at a listener-sized pool the p95 is under the 50 ms budget. The 50-connection
row measures queueing at saturation, not the procedure.

## Fool pass

- "Monthly partitions on a 4 GB managed instance will not hold 13 months at 500 vehicles." Conceded: the
  retention window is a parameter, the storage arithmetic is written above, and the sizing decision is
  flagged for the ops track before go-live.
- "If the partition job never runs, ingest silently fills the default partition and a later job run
  fails." Changed: `partition_status` exposes `default_rows` for alerting, the job raises a typed error
  with a runbook, and `db/post_migrate.sql` runs the job on every deploy.
- "Buffered records from a tracker that was offline for a month arrive out of order and the backwards
  flag fires constantly." Accepted: `clock_backwards` is a flag, not a rejection, deduped per
  `(imei, time)`; the trip engine reads by time, not arrival.
- "A replayed packet re-derives ignition edges against a moved `latest` and invents an edge." Changed:
  edges are derived only from the rows actually inserted in the call, so a replay inserts nothing and
  derives nothing.
- "Two records in one packet with the same timestamp and a page boundary between them lose a row to the
  time cursor." Changed: `positions_since` extends the page to the end of the equal-time group.
