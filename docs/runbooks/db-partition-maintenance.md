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
