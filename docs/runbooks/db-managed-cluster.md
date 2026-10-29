# The managed database cluster (DigitalOcean PostgreSQL 16)

How the Rada database is set up on DigitalOcean's managed PostgreSQL and kept right: creating the cluster, the
connection settings, what the first deploy does, the checks to run after it and after any restore, the
connection budget, and rotating passwords. Written by ops, reviewed by db (a `db-*` page). The droplet's own
Postgres for the first test drive is `deploy/local-postgres.sh`; everything from section C on applies to both.

## Roles at a glance

| Role | Login | Made by | Holds |
|---|---|---|---|
| `doadmin` | yes | DigitalOcean | CREATEROLE, CREATEDB, REPLICATION, **BYPASSRLS**; not a superuser. Runs init, the migrator, the nightly dump and restores |
| `rada_owner` | no | `radactl db init` | owns every schema, table and procedure; no BYPASSRLS |
| `rada_listener`, `rada_api`, `rada_worker` | yes | `radactl db init` | EXECUTE on the procedures in `db/grants.sql`, nothing else |

No other role ever gets BYPASSRLS. `doadmin` has it, which is why a restore must keep the dump's owners (G).

## A. Create the cluster (once)

1. DigitalOcean, Databases, PostgreSQL **16**, in the droplet's region. Size it from E.
2. Trusted sources: the droplet only. Nothing else, not the laptop: use the droplet for psql.
3. Download the CA certificate from the cluster's overview and install it on the droplet:
   `install -m 0644 -o root -g root ca-certificate.crt /etc/rada/do-ca.crt`.
4. Use the **direct** port, 25060. Never point Rada at a DigitalOcean connection pool (port 25061): in
   transaction mode it breaks asyncpg's prepared statements, and every pool size in E is already Rada's own.

## B. The settings in `/etc/rada/env`

```
RADA_DB_ADMIN_DSN='postgresql://doadmin:<doadmin password>@<host>:25060/defaultdb?sslmode=verify-full&sslrootcert=/etc/rada/do-ca.crt'
RADA_DB_OWNER_DSN='postgresql://doadmin:<doadmin password>@<host>:25060/rada?sslmode=verify-full&sslrootcert=/etc/rada/do-ca.crt'
RADA_DB_LISTENER_DSN='postgresql://rada_listener:<new password>@<host>:25060/rada?sslmode=verify-full&sslrootcert=/etc/rada/do-ca.crt'
RADA_DB_API_DSN='postgresql://rada_api:<new password>@<host>:25060/rada?sslmode=verify-full&sslrootcert=/etc/rada/do-ca.crt'
RADA_DB_WORKER_DSN='postgresql://rada_worker:<new password>@<host>:25060/rada?sslmode=verify-full&sslrootcert=/etc/rada/do-ca.crt'
```
- **Keep the single quotes.** `deploy.sh` reads the file with bash, which ends an unquoted value at the `&`, so
  the DSN it sees would be unset while systemd's units see it whole. Then run
  `/opt/rada/current/.venv/bin/radactl ops env-check` (or let the next deploy run it first). It names every
  malformed, unknown, missing or invalid key, including a process DSN with the wrong role or no `verify-full`.
- The three process passwords are yours to make: `openssl rand -base64 24 | tr -d '/+=' | cut -c1-32`, one each.
  Letters and digits only, so the DSN needs no escaping. Init sets them in the database (C); you never type
  them into psql.
- `<host>` is the cluster's private hostname when the droplet is in the same VPC, else the public one. Either
  way `verify-full` checks it against the CA.
- The file stays root:root 0600, and a copy goes into the break-glass kit on every change.

## C. The first deploy, and every deploy after it

`deploy/deploy.sh` runs `radactl db init` as `RADA_DB_ADMIN_DSN`, then `radactl db migrate` as
`RADA_DB_OWNER_DSN`, before it switches anything. Init is idempotent. Each time it:
- refuses at once, naming the roles, if the admin lacks the ADMIN option on an existing process role (PostgreSQL
  16 needs it to alter a role; `doadmin` holds it on the roles it created);
- creates whatever of `rada_owner` and the three process roles is missing;
- re-applies each process role's statement and idle-in-transaction limits;
- sets a process role's password only when a login with its DSN fails, and then sends a SCRAM-SHA-256 verifier,
  never the password;
- grants `rada_owner` to the admin `with inherit true, set true` only if either is missing, and refuses unless
  both hold;
- creates the `rada` database owned by `rada_owner` if it is missing, and sets its idle-in-transaction limit.

**Check after the first deploy** (and after any change to the cluster's roles), on the droplet:
```
set -a; . /etc/rada/env; set +a
psql "$RADA_DB_ADMIN_DSN" -c "select pg_has_role(current_user, 'rada_owner', 'SET') as set_owner,
  pg_has_role(current_user, 'rada_owner', 'USAGE') as inherit_owner,
  (select string_agg(rolname, ' ' order by rolname) from pg_roles
   where rolname in ('rada_listener', 'rada_api', 'rada_worker')
     and pg_has_role(current_user, oid, 'MEMBER WITH ADMIN OPTION')) as admin_of"
psql "$RADA_DB_ADMIN_DSN" -c "select rolname, rolcanlogin, rolsuper, rolbypassrls, rolconfig from pg_roles
  where rolname like 'rada\_%' order by rolname"
```
- `set_owner` and `inherit_owner` are both `t`, and `admin_of` lists all three process roles. Init checks this
  on every deploy too; this is the same check, by hand.
- Every `rada_*` row shows `rolsuper` and `rolbypassrls` false, `rolcanlogin` false only for `rada_owner`, and
  the `statement_timeout` in `rolconfig` (2s listener, 5s api, 60s worker).

## D. Let the admin see every session (once, optional)

`pg_stat_activity` shows other roles' transactions only to a member of `pg_read_all_stats`, and
`worker-backlog.md` D needs that to find what holds the outbox horizon. Give it to `doadmin` only:
```
psql "$RADA_DB_ADMIN_DSN" -c "grant pg_read_all_stats to doadmin"
```
Never grant it to `rada_owner` or a process role; no Rada code reads another session. If the cluster refuses
the grant, the horizon query sees only `doadmin`'s own sessions; ask DigitalOcean support rather than widening
anything else.

## E. Connection budget

Each process holds a pool; the cluster must fit the peak with room to spare.

| Holder | Connections | Where the number lives |
|---|---|---|
| listener | 8 (pool 2 to 8) | `rada/devices/main.py` |
| worker | 8 | `RADA_WORKER_DB_POOL_MAX` |
| API | 5 until it is composed | `rada.core.db.Db.connect` default |
| `radactl` one-shots (devices, SMS budget, adapters) | 2 | each command's own pool |
| init, then the migrator, during a deploy | 1 | one connection, one after the other |
| nightly dump | 1 | `pg_dump` |
| restore drill, when it targets this cluster | 3 | `pg_restore --jobs=2`, then the checks |
| psql by hand | 2 | |
| **Peak** | **30** | |

A unit's restart stops the old process before the new one starts, so pools never double during a deploy. Read
the real limit on the cluster rather than trusting a plan table:
```
psql "$RADA_DB_ADMIN_DSN" -At -c "select current_setting('max_connections')::int
  - current_setting('superuser_reserved_connections')::int
  - current_setting('reserved_connections')::int as usable,
  (select count(*) from pg_stat_activity where backend_type = 'client backend') as in_use_now"
```
DigitalOcean keeps a few connections for itself on top of that, so `usable` must exceed the peak by at least 5.
If it does not, point the drill at its own cluster (`RADA_DRILL_ADMIN_DSN`, `restore.md` B), which saves 3, or
take the next plan size. Change this table whenever a pool size changes.

## F. Rotate a password

- **A process role.** Make a new password (B) and edit that role's DSN in `/etc/rada/env`. Then deploy the
  running release again (`deploy.sh <same release>`): init finds that the DSN no longer logs in, sets the new
  verifier, and the restart moves every unit onto it. Between init and the restart (the migrate runs in
  between) that unit's pool cannot open a new connection with the old password, while connections it already
  holds keep working. A short burst of `DbUnavailable` from that unit then is expected and ends with the
  restart. Never run `radactl db init` alone and leave the units running: the burst would not end.
- **`doadmin`.** Reset it in DigitalOcean's panel, then edit `RADA_DB_ADMIN_DSN`, `RADA_DB_OWNER_DSN` and the
  break-glass copy. No unit uses it, so nothing restarts.
- After either, update the break-glass kit.

## G. After any restore

**A restore always keeps the dump's owners and privileges** (`restore.md`, first check). One that drops them
hands every procedure to `doadmin`, which bypasses row level security, and makes internal procedures executable
by every login. pg_restore reports no error, and `db migrate` cannot repair it. On the restored database:
```
psql "$RADA_DB_OWNER_DSN" -c "select core.assert_rada_owned()"         # raises unless rada_owner owns everything
psql "$RADA_DB_OWNER_DSN" -c "select core.assert_no_public_execute()"  # raises if PUBLIC can execute any Rada function
```
Both must return a single empty row. If either raises, drop the copy and restore again as `restore.md` says.
`radactl db migrate` refuses a copy that fails the first; the nightly drill fails on either.
