# Database or droplet disk filling

Covers alerts 17, 18 and 19. Pre-mortem 1 failure 3: at 95 % the managed cluster goes read-only, ingest
fails, the listener stops ACKing (correct) and the trackers buffer until they wrap. Act at 70 %.

## Symptoms

- DigitalOcean database disk alert at 70 %, or `node_filesystem_avail_bytes` under 30 % on the droplet.
- `ingest_batch` failing with a write error; `rada_listener_internal_errors_total` climbing.
- `rada_partition_months_ahead` under 2, or rows sitting in a default partition.

## First checks

```
ssh root@100.119.171.20
df -h /                                        # droplet
du -xh --max-depth=1 / 2>/dev/null | sort -h | tail -12
journalctl --disk-usage
ls -lh /var/backups/rada
set -a; . /etc/rada/env; set +a
psql "$RADA_DB_WORKER_DSN" -c 'select * from telemetry.partition_status()'
```
For the managed cluster, read disk use on its DigitalOcean page. For the local Postgres phase,
`du -sh /var/lib/postgresql/16/rada` (Rada's dedicated cluster; `main` belongs to other apps).

## Fix, in order of safety

1. **Droplet disk: reclaim the obvious.** Old releases are pruned to three by `deploy.sh`; local backup
   copies are pruned to two days once uploads work. If an upload has been failing, local dumps accumulate:
   ```
   ls -lh /var/backups/rada
   rclone copy /var/backups/rada/<newest> <remote>/<year>      # then
   find /var/backups/rada -name 'rada-*' -mtime +2 -delete
   journalctl --vacuum-size=300M
   ```
2. **Database: apply retention.** This is the designed relief valve, and it is reversible only from backups,
   so confirm the newest backup is good first (`docs/runbooks/restore.md` section A).
   ```
   psql "$RADA_DB_WORKER_DSN" -c 'select telemetry.job_apply_retention(13, 3)'
   psql "$RADA_DB_WORKER_DSN" -c 'select * from telemetry.partition_status()'
   ```
   Raw packets keep 3 months, positions 13 months (ADR-0024). Dropping a partition is instant and frees the
   space immediately; `delete` would not.
3. **Create missing partitions.** A default partition with rows blocks the next month's partition:
   ```
   psql "$RADA_DB_WORKER_DSN" -c 'select telemetry.job_ensure_partitions(3)'
   ```
   If it raises `default_partition_not_empty`, follow `docs/runbooks/db-partition-maintenance.md`.
4. **Resize.** For the managed cluster, resize the plan from the control panel (minutes, with a brief
   failover). For the droplet, resize the volume. Do this rather than deleting data that retention would keep.
5. **Only then consider shortening retention**, and say so on the board: shorter raw retention costs the
   ability to replay the trip engine over that period.

## What not to do

- Do not `truncate` or `delete from` anything: all data access is through procedures, and a manual delete
  breaks the money invariants and the audit trail.
- Do not stop the listener to "reduce writes": the trackers buffer anyway and you lose the rejected-connection
  record.
- Do not delete the current `records.jsonl` on the shared droplet; it is the legacy stack's only GPS history
  (memory `legacy-fmb-data-persistence`).

## Verification

```
df -h /
psql "$RADA_DB_WORKER_DSN" -c 'select * from telemetry.partition_status()'
radactl canary run
```
Disk under 70 %, at least two months of partition headroom, default partitions empty, canary green.

## Follow-up

- If retention had never run, fix the timer and its healthchecks slug rather than running it by hand again.
- Record the growth rate (GB per week per tracker) so the next resize is planned, not an emergency.
