# ADR-0022: Managed PITR plus nightly encrypted logical dumps to Spaces, with a monthly asserted restore

## Status
Accepted (2026-10-16, track B)

## Context

The data lives in one DigitalOcean managed PostgreSQL 16 cluster. The droplet is disposable (pre-mortem 2 in
`docs/ops/README.md`), the cluster is not: positions, payments and the audit log are the product. The
hand-off asks for documented PITR settings, a nightly logical dump to Spaces with retention, a
`radactl ops restore-drill` that restores last night's dump into a temporary database and asserts row
counts per schema, and a monthly schedule with a healthchecks.io check.

The-fool pre-mortem on this decision: (a) backups that were never restored are a hope, not a backup; (b)
a dump stored next to the database (same provider, same region, same account) does not survive the
account; (c) an encryption key that exists only on the droplet dies with it (pre-mortem 2 failure 3); (d)
a drill that reports "restored OK" without comparing anything passes by accident; (e) a logical dump
taken while the 03:00 rollover runs captures a half-day.

## Decision

1. **Primary**: the managed cluster's daily backups and point-in-time recovery (7 days on DigitalOcean)
   cover operator mistakes and cluster faults. Documented in `docs/runbooks/restore.md` section A.
2. **Secondary**: `radactl ops backup` runs nightly at 00:30 UTC (03:30 Nairobi, after the operating-day
   rollover and the hesabu job) from the droplet as the `rada` user via `rada-backup.timer`. It takes
   `pg_dump --format=custom` with the owner DSN, keeping owners and privileges (amended 2026-10-23: a dump
   without them restores every object owned by the restoring admin, which bypasses RLS, and loses the
   `revoke ... from public` in `grants.sql`; `restore.md`, first check), writes a manifest
   (`core.table_counts()` per relation, migration version, dump size, SHA-256), encrypts dump and manifest
   with `age` to the public recipient in `RADA_BACKUP_AGE_RECIPIENT`, uploads both with `rclone` to a
   private Spaces bucket in a different region from the droplet, prunes remote objects older than
   `RADA_BACKUP_KEEP_DAYS` (30) and local copies older than 2 days, and pings healthchecks `nightly-backup`
   at start, success and failure.
3. **Keys**: the `age` private key is held in the break-glass kit and, root-only, on the droplet for the
   drill (`/etc/rada/backup.key`, mode 0600). Spaces access keys are per-bucket keys with no other
   permission. Both are mirrored in the kit on every change (`docs/runbooks/break-glass.md`).
4. **Drill**: `radactl ops restore-drill` runs monthly (`rada-restore-drill.timer`, 2nd of the month
   04:00 UTC) and on demand. It downloads the newest dump, decrypts, restores into a throwaway database
   `rada_drill_<date>` on the target server (`--target-admin-dsn`; default the managed cluster itself, so
   no second Postgres to run; a local server for developer drills), asserts that `pg_restore` reported no
   errors, that the migration version matches, that every relation's row count equals the manifest, and
   that the database's own restore checks pass on the copy (`core.assert_rada_owned()`: every object owned
   by `rada_owner`; `core.assert_no_public_execute()`: no Rada function executable by PUBLIC), then drops
   the database. Any leftover `rada_drill_*` database from a crashed drill is dropped at the
   start. It pings healthchecks `restore-drill`; a miss or a failure pages.
5. **Targets**: RPO 24 h for provider or account loss (the dump), minutes for cluster faults (PITR). RTO
   2 h for a full rebuild (`docs/runbooks/rebuild-droplet.md` plus `restore.md`), rehearsed before go-live
   and quarterly, times recorded in `docs/ops/drills.md`.

## Consequences

### Positive
- Two independent mechanisms with different failure domains (provider snapshots and our own encrypted
  files in another region).
- The drill proves restorability every month with a real comparison, and pages when it does not run.
- No extra database server to maintain on the droplet.

### Negative
- A full `count(*)` manifest costs a few seconds of load nightly; acceptable at MVP volumes, revisit at
  10 M positions a month.
- Restoring into the production cluster for the drill borrows its disk and CPU for the duration; the
  drill runs at 04:00 UTC and drops the database at the end.
- `core.table_counts()` is requested from the DB session; until it exists the drill asserts only the
  relation list and the migration version.

### Neutral
- Spaces storage for 30 nightly dumps of an MVP database is a few GB.

## Alternatives considered

- **Managed backups only**: one provider, one account, no copy we control; rejected.
- **Streaming replication to a second cluster**: cost and complexity for one person; deferred.
- **Local Postgres on the droplet for drills**: a second server to patch and rebuild; rejected.
- **boto3 for the upload**: a large dependency tree in the application venv; `rclone` is one binary from
  the Ubuntu archive and also handles retention; chosen.

## References
- `docs/runbooks/restore.md`, `docs/runbooks/break-glass.md`, `docs/ops/drills.md`, `docs/ops/monitors.md`.
- Plan 6.9 and 12, hand-off backlog item 5, `docs/ops/README.md` pre-mortem 2 failures 3 and 5.
