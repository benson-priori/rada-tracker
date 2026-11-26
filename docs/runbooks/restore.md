# Restore the database

Two mechanisms, different failure domains (ADR-0022): the provider's point-in-time recovery for cluster and
operator faults, and our own encrypted nightly dump in object storage for anything that takes the provider or
the account with it. Targets: RPO 24 hours for provider loss, minutes for a cluster fault; RTO 2 hours for a
full rebuild.

Read this whole page before typing anything. A restore is the one operation that can lose data if rushed.

## First check: can the restoring role validate constraints and keep the owners

**Every restore keeps the dump's owners and privileges. Never pass `--no-owner` or `--no-privileges`.**
Without them, every object comes back owned by the restoring admin, which is a superuser or holds `BYPASSRLS`
(DigitalOcean's `doadmin` does). Every security-definer procedure then runs as that admin, so row level
security is off inside all of them. The `revoke ... from public` in `grants.sql` is lost too, so any role can
run internal procedures. pg_restore reports no error for either, and `radactl db migrate` does not repair it
(measured 2026-10-23: 257 functions and 70 tables owned by `postgres`, 0 errors). Since 2026-10-23,
`radactl db migrate` refuses such a copy (`core.assert_rada_owned()`, naming this page), and so does the drill.

Under `force row level security` PostgreSQL refuses to validate a foreign key whose referenced table is
subject to RLS for the restoring role, and `pg_restore` logs the error, carries on, and leaves the constraint
out. A restore that runs as the table owner therefore comes back **missing foreign keys**, silently (measured
on 2026-10-16: 22 of 24). Only a superuser or a role with `BYPASSRLS` can validate them.

```
set -a; . /etc/rada/env; set +a
psql "$RADA_DB_OWNER_DSN" -c "select rolname, rolsuper, rolbypassrls, pg_has_role(current_user, 'rada_owner', 'SET') as set_owner, pg_has_role(current_user, 'rada_owner', 'USAGE') as inherit_owner from pg_roles where rolname = current_user"
```

- `rolsuper` or `rolbypassrls` true, and `set_owner` and `inherit_owner` true: restore with no `--role`, as
  `radactl ops restore-drill` does. The connecting role does the work and pg_restore sets each object's owner
  back to `rada_owner`. A superuser shows true everywhere. `radactl db init` grants `doadmin` both on
  `rada_owner`.
- `set_owner` or `inherit_owner` false: run `radactl db init` against this cluster first. pg_restore cannot
  hand objects to `rada_owner` otherwise.
- `rolsuper` and `rolbypassrls` both false: restore with `--role=rada_owner`, still keeping owners and
  privileges. Then **check the constraint count afterwards** (step D) and expect missing foreign keys. Either
  restore as a role that has one of the two, or accept that the affected constraints must be added by hand
  after the restore. Record the answer in `docs/ops/dependencies.md`.

Migration 0010 dropped the two constraints this affected, but migration 0014 restored them
(`devices.commands.commands_imei_fkey`, `telemetry.latest.latest_imei_fkey`) and the guard that forbade such
foreign keys is gone. So on the current schema a restore by a role with neither attribute **does** lose them:
this check is a requirement on the restoring role, not a formality. The drill catches it by comparing the
restored foreign keys with the dump's own table of contents (`tests/ops/test_drills.py`).

## What the backup contains

Four files per night, all encrypted with `age` when a recipient is configured: the database dump
(`rada-<stamp>.dump`), the manifest (`rada-<stamp>.manifest.json`, with per-relation row counts, the
migration version and the dump's SHA-256) and the cluster roles (`rada-<stamp>.roles.sql`, from
`pg_dumpall --roles-only --no-role-passwords`). The dump keeps every object's owner and every grant (dumps
taken before 2026-10-23 did not; restore none of those). `pg_dump` saves one database, so after a **cluster**
loss the order is:
1. Create the roles: all four `rada_*` roles, or every grant in the dump fails. Use `radactl db init` as the
   cluster's admin (on a droplet's own Postgres, run `deploy/local-postgres.sh` first: it makes only that admin,
   `rada_admin`), or the roles file.
2. Restore the data.
3. Run `radactl db migrate` for any newer migrations. It refuses a copy whose objects are not all owned by
   `rada_owner`.
4. Recreate the backup role (next section), or the next night's backup fails.

A fourth file holds the install photos: `rada-<stamp>.objects.tar`, an uncompressed tar of `RADA_OBJECT_DIR`
taken right after the dump, so every photo a dumped record names is in it. The manifest records its SHA-256,
photo count and bytes, and the restore drill checks both against the archive. An empty `objects_file` in the
manifest means that night had no photo archive (the store was missing or unreadable; the log says
`photo archive failed`), while the dump itself is still good. To put the photos back, as root, with the API
stopped:

```sh
age -d -i /etc/rada/backup.key -o /tmp/objects.tar rada-<stamp>.objects.tar.age
sha256sum /tmp/objects.tar                     # must equal objects_sha256 in the manifest
install -d -o rada -g rada -m 0700 /var/lib/rada/objects
tar -xf /tmp/objects.tar -C /var/lib/rada/objects --no-same-permissions --no-overwrite-dir
chown -R rada:rada /var/lib/rada/objects && chmod -R go-rwx /var/lib/rada/objects
rm /tmp/objects.tar
radactl adapters check                         # objects-disk must pass: owner rada, no group or other bits
```

## The backup role

`pg_dump` cannot run as `rada_owner`: `force row level security` binds the owner too, and the dump stops at
`alerts.alerts` with "query would be affected by row-level security policy". Never give the owner BYPASSRLS
(every security-definer procedure would then run with RLS off), and never dump with `--enable-row-security`
(the copy would silently hold only the rows no policy hides). The dump runs as `rada_backup`, which has
BYPASSRLS and `pg_read_all_data` and nothing else. Its DSN lives in `/etc/rada/backup.env`, which only
`rada-backup.service` reads (`tests/ops/test_unit_release.py`). The row counts in the manifest still come from
the owner, the only role that may call `core.table_counts`.

Once per cluster, as root on the droplet. Only a superuser may grant BYPASSRLS, and nothing secret is printed:
```
umask 077
pw=$(openssl rand -hex 24)
printf "create role rada_backup login bypassrls nosuperuser nocreatedb nocreaterole connection limit 2 password '%s';\ngrant pg_read_all_data to rada_backup;\ngrant connect on database rada to rada_backup;\n" "$pw" \
  | sudo -u postgres psql -p 5433 -X -v ON_ERROR_STOP=1 -d rada
printf 'RADA_DB_BACKUP_DSN=postgresql://rada_backup:%s@127.0.0.1:5433/rada\n' "$pw" > /etc/rada/backup.env
chmod 600 /etc/rada/backup.env; unset pw
systemctl start rada-backup.service; journalctl -u rada-backup -n 20 --no-pager -o cat; ls -l /var/backups/rada
```
A release older than this change dumps as the owner whatever the file says, so the job fails until a
release carries it.

## A. Point-in-time recovery, managed cluster (first choice)

Use when the cluster is intact but the data is wrong: a bad migration, a mass update, a dropped partition.

1. Stop writing, so the damage does not continue and the restore target is stable:
   ```
   ssh root@100.119.171.20
   systemctl stop rada-worker rada-api
   systemctl stop rada-listener          # trackers buffer in flash; this is the price of a clean restore
   ```
2. In the DigitalOcean control panel, Databases, the cluster, Backups: restore to a timestamp **just before**
   the damage. DigitalOcean restores into a **new cluster** (it does not overwrite), which takes 10 to 40
   minutes depending on size.
3. When the new cluster is up, point Rada at it: update every `RADA_DB_*_DSN` in `/etc/rada/env`, keep the old
   cluster untouched until the new one is verified.
4. Re-run the migrator so procedure checksums and any newer migrations are applied:
   ```
   set -a; . /etc/rada/env; set +a
   RADA_DB_ADMIN_DSN="$RADA_DB_OWNER_DSN" /opt/rada/current/.venv/bin/radactl db migrate
   ```
5. Verify (section D), then start the units and destroy the old cluster only after a day of normal operation.

## B. Restore the nightly dump into a throwaway database (safe, non-destructive)

This is what `radactl ops restore-drill` does every month, and the right first move when you need to **read**
yesterday's data rather than replace today's.

```
ssh root@100.119.171.20
set -a; . /etc/rada/env; set +a
/opt/rada/current/.venv/bin/radactl ops restore-drill --keep
```
It takes the newest manifest and dump from `RADA_BACKUP_DIR` (fetching from `RADA_BACKUP_REMOTE` when the
local copy is gone), decrypts with `/etc/rada/backup.key`, verifies the checksum, restores into
`rada_drill_<timestamp>`, and compares every relation's row count with the manifest, including
`core.schema_migrations` and `core.proc_versions`. It then runs the database's own restore checks on the copy:
`core.assert_rada_owned()` fails the drill when any object is not owned by `rada_owner`, and
`core.assert_no_public_execute()` when PUBLIC can execute any Rada function. With `--keep` it
leaves the database in place for you to query. Drop it when done:
```
dropdb --if-exists --force rada_drill_<timestamp>
```

**Where it restores, and what that holds up.** Outbox delivery waits for the oldest open write transaction in
the whole **cluster**, not only in the `rada` database (ADR-0032), and each table's COPY is one write
transaction, as is each index build and each foreign-key validation. A drill that restores into the live
cluster therefore holds every outbox consumer for as long as its longest COPY, index build or constraint
validation runs (on the positions table the last two can outlast the copy): trips close late, payments match late, owner notices go out late, and alert 7
(`oldest_pending` over 60 s) can page. Nothing is lost; delivery resumes when the copy commits. Three rules
follow (DB-11):

1. Restore into a separate cluster. Set `RADA_DRILL_ADMIN_DSN` in `/etc/rada/env` to the admin DSN of a
   PostgreSQL 16 cluster that holds no live database, or pass `--target-admin-dsn`. The drill logs
   `restore drill on the live cluster` and says so in its summary whenever the target has the same host and
   port as `RADA_DB_WORKER_DSN`.
2. Until that cluster exists, run it at night only. The timer fires on the 2nd at 04:30 Nairobi (01:30 UTC),
   after the 03:30 backup and before operating hours start at 05:00. A manual `restore-drill` in the day is
   for an incident, never for practice; if you must, tell the second person first, since alert 7 may page.
3. Read-only use of yesterday's data (`--keep`) holds nothing once the restore has finished, so querying the
   kept database is safe at any hour.

What the drill cluster needs (the user provisions it; see `status-ops.md`):
- PostgreSQL 16.
- An admin role that has `CREATEDB`, is a superuser or holds `BYPASSRLS`, and can `SET ROLE` to `rada_owner`
  and inherit it (first check above).
- All four `rada_*` roles, since the drill database is owned by `rada_owner` and the dump's grants name the
  others. `radactl db init` against the drill cluster's admin DSN creates them and the admin's grant.

It also needs disk for one restored copy of the largest dump plus headroom; the droplet's
egress allowlist admitting its host and port; and no live database on it, ever. A small DigitalOcean managed
cluster, or PostgreSQL on a throwaway droplet that is destroyed after the drill, both qualify.

## C. Restore the nightly dump over the live database (last resort)

Only when A is impossible (account or region loss) and the data must be back in place. Everything written
since the dump is lost, so write down the dump timestamp and tell the user before starting.

1. Stop every unit as in A.1.
2. Confirm the dump first, in a throwaway database (section B). Never restore an unverified dump over live data.
3. Create a fresh, empty database and restore into it, then switch the DSNs to it. Do not restore into the
   existing database: a partial restore over live rows is unrecoverable. The restore keeps owners and
   privileges and passes no `--role` when the first check shows a superuser or `BYPASSRLS`; add
   `--role=rada_owner` only when it shows neither.
   ```
   set -a; . /etc/rada/env; set +a
   createdb -T template0 -O rada_owner rada_restored_$(date -u +%Y%m%d)
   age -d -i /etc/rada/backup.key -o /tmp/rada.dump /var/backups/rada/rada-<stamp>.dump.age
   pg_restore --jobs=2 \
     --dbname="$(printf '%s' "$RADA_DB_OWNER_DSN" | sed 's#/rada$#/rada_restored_'"$(date -u +%Y%m%d)"'#')" /tmp/rada.dump
   shred -u /tmp/rada.dump
   ```
4. Point `/etc/rada/env` at the restored database, run `radactl db migrate`, verify (D), start the units.
5. Keep the damaged database until the restore has run for a day.

## D. Verification (every path)

```
set -a; . /etc/rada/env; set +a
psql "$RADA_DB_OWNER_DSN" -c "select version, name, applied_at from core.schema_migrations order by version desc limit 5"
psql "$RADA_DB_OWNER_DSN" -c "select count(*) as procedures from core.proc_versions"   # not 0
psql "$RADA_DB_OWNER_DSN" -c "select * from core.table_counts()"      # against the manifest, when published
psql "$RADA_DB_OWNER_DSN" -c "select core.assert_rada_owned()"        # raises unless rada_owner owns everything
psql "$RADA_DB_OWNER_DSN" -c "select core.assert_no_public_execute()" # raises if PUBLIC can execute any Rada function
/opt/rada/current/.venv/bin/radactl ops readyz
systemctl start rada-listener rada-worker rada-api
/opt/rada/current/.venv/bin/radactl canary run
journalctl -u rada-listener -o cat -f | jq -c 'select(.msg|test("ACK"))'
```
Checks that matter: migration version matches the running release, `core.proc_versions` came back, row counts
match the manifest (or the pre-incident numbers), `rada_owner` owns every object and no Rada function is
executable by PUBLIC (if either fails, the copy was restored without owners or privileges: drop it and restore
again as the first check says), every role is ready, the canary is green, and the trackers' buffered records are
landing without duplicating (`rada_listener_duplicate_records_total` rises, `records_total` rises).

**The outbox delivers an event written after the restore.** This is the standing end-to-end check after any
restore, whichever section you came from. A dump restored into a new cluster brings old cursors with it; the
migrate step runs `core.events_rebase` so that new events sort after them (db's fix for the restore case,
ADR-0032 amendment). This proves it on the restored database instead of trusting it. Run the three commands
with the units still stopped (before the `systemctl start` line above), so nothing else moves the counts, then
start the units and watch the backlog fall:
```
psql "$RADA_DB_WORKER_DSN" -c "select consumer, backlog, oldest_pending from core.events_backlog()"
psql "$RADA_DB_WORKER_DSN" -c "select core.security_alert('restore_check', 'low', 'restore', '{\"check\": \"outbox\"}')"
psql "$RADA_DB_WORKER_DSN" -c "select consumer, backlog, oldest_pending from core.events_backlog()"
```
- Right after the append, **every** consumer's `backlog` is one higher than before. A consumer whose backlog
  did not rise has its cursor past the new event: delivery to it is silently broken, and alert 7 cannot see
  it because its backlog reads low. Stop, keep the units stopped, and raise it with the db session
  (`core.events_rebase`) before going on.
- Within a minute of the worker running, every `backlog` is back to its earlier value or lower and
  `oldest_pending` is recent: the event was delivered. A backlog that holds while `oldest_pending` ages means
  an open writer somewhere on the cluster is holding the horizon (`docs/runbooks/worker-backlog.md` section D).
- A consumer that has never registered (`core.events_register`; until db's outbox step 3, never claimed) has
  no row yet. Until the worker runs (it is not deployed today), only the first bullet can be checked; record
  that in the restore notes.

The `restore_check` alert also leaves an audit row with no actor, which is the record that the check ran.

## Follow-up

- Record the restore in `docs/ops/drills.md` with elapsed time, dump timestamp and data lost, if any.
- If the dump was older than 24 hours, find out why the nightly job did not run (alert 20) before anything else.
- If any step here was wrong or missing, fix it the same day: the next person running it may be the second
  person, alone.
