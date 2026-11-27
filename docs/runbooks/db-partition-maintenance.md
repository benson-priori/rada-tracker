# Runbook: telemetry partition maintenance

Tables: `telemetry.positions` (partitioned by `time`), `telemetry.raw_packets` (partitioned by
`received_at`). Partitions are UTC months named `<table>_YYYYMM`; each parent has a DEFAULT partition.

## Normal operation

- The worker runs `select telemetry.job_ensure_partitions(3)` daily and `radactl db migrate` runs it
  through `apps/api/db/post_migrate.sql` on every deploy. It creates the current month and three ahead.
- The worker runs `select telemetry.job_apply_retention(13, 3)` nightly at 03:00 Nairobi: positions
  older than 13 whole months and raw packets older than 3 are detached and dropped; old
  `telemetry.device_events` rows are deleted.
- `select * from telemetry.partition_status()` reports, per table, the partition count, the months of
  headroom after the current month and the rows sitting in the default partition. Alert when
  `months_ahead < 2` or `default_rows > 0`.

## Symptom: `default_rows > 0`

Rows for a month that had no partition were routed to the default partition. Ingest did not fail, but the
partition job will refuse to create that month (`RD409 default_partition_not_empty`) because the new
partition would overlap rows in the default partition.

1. Find the months involved, as `rada_owner`:
   ```sql
   set role rada_owner;
   select set_config('app.bypass_rls', 'on', true);
   select date_trunc('month', time at time zone 'UTC') as month, count(*)
   from telemetry.positions_default group by 1 order by 1;
   ```
   Repeat for `telemetry.raw_packets_default` with `received_at`.
2. For each month, in one transaction, move the rows out, then let the job create the partition:
   ```sql
   begin;
   set role rada_owner;
   select set_config('app.bypass_rls', 'on', true);
   create temp table moved as
     select * from telemetry.positions_default
     where time >= '2027-03-01 00:00+00' and time < '2027-04-01 00:00+00';
   delete from telemetry.positions_default
     where time >= '2027-03-01 00:00+00' and time < '2027-04-01 00:00+00';
   select telemetry.job_ensure_partitions(3);
   insert into telemetry.positions select * from moved
     on conflict (imei, time, lat, lon, io_hash) do nothing;
   commit;
   ```
   The job only creates months from the current one forward; for an older month create the partition
   by hand with the same naming and bounds, then insert from `moved`.
3. Confirm `partition_status()` shows `default_rows = 0` and the expected headroom.

## Symptom: `months_ahead < 2`

The job has not run. Check the worker's schedule and its last error; run
`select telemetry.job_ensure_partitions(3)` by hand as the owner. Ingest keeps working through the default
partition in the meantime.

## Retention did not run or must be run by hand

```sql
set role rada_owner;
select telemetry.job_apply_retention(13, 3);
```
The detach and drop take a brief ACCESS EXCLUSIVE lock on the parent; run outside the busiest hours. To
keep a partition for an investigation, detach it instead of dropping:
```sql
alter table telemetry.positions detach partition telemetry.positions_202610;
alter table telemetry.positions_202610 rename to positions_202610_kept;
```
A detached partition is no longer counted by `partition_status()` or dropped by retention.

## Changing the horizon or the window

Both are job parameters: `job_ensure_partitions(p_months_ahead)` and
`job_apply_retention(p_keep_months, p_keep_raw_months)`. Change the worker's schedule, not the SQL.

## Adding an index to telemetry.positions

A migration cannot do this on its own. The runner wraps every migration in one transaction
(`rada/ops/migrate.py`), `CREATE INDEX CONCURRENTLY` cannot run inside a transaction, and a plain
`CREATE INDEX` on the parent takes ACCESS EXCLUSIVE on every partition at once - including the month the
listener is writing to, which would stall ingest for the length of the build.

So the migration creates the index on the parent only, and attaches the partitions one at a time:

```sql
create index <name> on only telemetry.positions(<cols>) [where <predicate>];
create index <name_default> on telemetry.positions_default(<cols>) [where <predicate>];
alter index telemetry.<name> attach partition telemetry.<name_default>;
```

`on only` writes a catalogue row and scans nothing. The index is **invalid** - the planner ignores it
entirely - until every partition has an index attached to it. A partition created later (by
`job_ensure_partitions`, or by `create table ... partition of` by hand) inherits and attaches it on its own,
which is why a fresh build comes out valid: `post_migrate.sql` runs `job_ensure_partitions` after the
migrations, so at migration time `positions_default` is the only partition there is.

On a database that already has monthly partitions, the rest is this runbook's job, after the deploy:

```sql
-- As rada_owner, one statement per partition, each outside a transaction. CONCURRENTLY takes only
-- SHARE UPDATE EXCLUSIVE, so ingest keeps writing while it builds.
create index concurrently positions_202611_legacy_first
    on telemetry.positions_202611(imei, time) where source = 'legacy';
alter index telemetry.positions_legacy_first attach partition telemetry.positions_202611_legacy_first;
```

List what is left, and confirm the parent went valid when the last one is attached:

```sql
select c.relname as partition,
       (select ci.relname from pg_inherits hi
        join pg_class ci on ci.oid = hi.inhrelid
        join pg_index xi on xi.indexrelid = ci.oid
        where hi.inhparent = 'telemetry.positions_legacy_first'::regclass and xi.indrelid = c.oid) as attached
from pg_class c join pg_inherits h on h.inhrelid = c.oid
where h.inhparent = 'telemetry.positions'::regclass
order by 1;

select indisvalid from pg_index where indexrelid = 'telemetry.positions_legacy_first'::regclass;
```

A null `attached` is a partition still to build. Do not look for the index by name: a partition that inherited
it carries a name Postgres chose, `positions_202612_imei_time_idx` rather than anything with `legacy_first` in
it, so what the query asks is which partition has an index attached to the parent, not what it is called.

`indisvalid = false` after the last attach means a partition was missed - the query above names it. A
`CREATE INDEX CONCURRENTLY` that fails leaves an invalid index of its own behind; drop it (also
`concurrently`) and build it again rather than attaching it.

Until the parent is valid the reads that want it fall back to what they did before, which is slower but
correct: `telemetry.legacy_day_counts` reads the device's history twice instead of once, so run the attaches
in the same maintenance window as the deploy rather than leaving them for later.
