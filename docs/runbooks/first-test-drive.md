# First test drive: one real tracker on the new listener

Goal: a Teltonika FMB140/150 already configured for the existing droplet on TCP 5027 sends records to the new
`rada-listener` backed by a dedicated PostgreSQL 16 cluster (`16/rada` on 5433) running on the droplet itself,
with a one-command way back to the legacy `fmb-listener`. Nothing here needs the managed cluster, Caddy or the
API. The user decides when each step runs; nothing is pointed at the droplet until then.

Time budget: 45 minutes including the drive. Tracker data loss risk: none (the tracker buffers in flash while
no listener ACKs; a stopped listener costs nothing but delay).

## What is special about this droplet

- `164.90.218.101` (`ubuntu-s-1vcpu-2gb-fra1`) is shared: an unrelated Business Central application serves
  443 on it. The full bootstrap profile (Caddy on 80/443, default-deny firewall, nightly reboot) would hurt that
  application, so this runbook uses `RADA_BOOTSTRAP_PROFILE=minimal`: Python 3.13, the `rada` user, a local
  PostgreSQL 16 sized to the 2 GB of RAM, nothing else. The hardened profile is for the dedicated Rada droplet.
- Reach it over Tailscale (`ssh root@100.119.171.20`), never by its public address: the DigitalOcean cloud
  firewall allowlists source IPs on 22 and the Airtel address rotates out of it; ICMP is dropped there, so
  `ping` proves nothing (see memory `droplet-ssh-access-traps`).
- The legacy stack keeps all GPS history in `/var/lib/fmb-listener/records.jsonl` (logrotate at 16 MiB) and
  the read-only `fmb-dashboard` shows the last 16 MiB of that file. While `rada-listener` owns port 5027 the
  legacy listener is stopped, so the legacy dashboard shows nothing new; rolling back resumes it. Nothing in
  `/var/lib/fmb-listener` is modified by any step below.
- Readiness of `deploy.sh`: its control flow (hashed-only install, legacy hand-over, readiness gate, fall-back
  to the previous release or the legacy unit, explicit rollback, refusal without a lockfile) is covered by
  `deploy/tests/deploy_harness.sh`, which runs on Linux in CI. It has not yet run on a real host; this test
  drive is its first. The DigitalOcean snapshot in step 3 below is the safety net for anything the harness
  cannot see (package installation, PostgreSQL, systemd on this particular box).

## Before touching the droplet (laptop)

1. Local tests green from `apps/api`: `pytest -q`, `radactl db test`.
2. `apps/api/requirements.lock` is current (`radactl ops lock` after any dependency change).
3. Snapshot the droplet in DigitalOcean (control panel, Snapshots). This is the real rollback of last resort.
4. Copy the source tree to the droplet (no GitHub clone needed), from the repo root:
   ```
   tar --exclude=.venv --exclude=.local --exclude=.git --exclude=node_modules --exclude=__pycache__ \
       --exclude=.pytest_cache --exclude=.ruff_cache --exclude=.hypothesis --exclude='*.egg-info' \
       -czf rada-src.tgz .
   scp rada-src.tgz root@100.119.171.20:/root/
   ssh root@100.119.171.20 'rm -rf /root/rada-src && mkdir /root/rada-src && tar -xzf /root/rada-src.tgz -C /root/rada-src'
   ```
   `deploy.sh` installs from that directory when `RADA_SOURCE_DIR=/root/rada-src` is set in the env file.
5. Confirm the copy is usable by Linux. This path does not go through git, so no `.gitattributes` rule
   normalises anything: a Windows line ending in a shell script would make bash fail on its first line.
   ```
   ssh root@100.119.171.20 'grep -rlUP "\r" /root/rada-src/deploy /root/rada-src/apps/api/db; echo "exit $? (1 means clean)"'
   ```
   Those are the two directories Linux tools consume tonight: the shell scripts and unit files under
   `deploy`, and the SQL that `radactl db test` hands to `psql`. Convert anything listed, one file at a time,
   with `sed -i 's/\r$//' <file>`, and re-run the check.

   Three cautions. `-P` makes grep interpret the escape itself, so no shell quoting is involved; do not build
   that pattern with a shell escape inside an `ssh` command or a loop, because an empty pattern matches every
   line and the check then silently passes everything, which caught two sessions tonight. Do not widen the
   check to the whole tree: most hits are tool caches, which the tar above now excludes, and the rest are
   Markdown, which Linux does not care about. And never convert a `.ps1` file: `.gitattributes` declares
   `*.ps1 text eol=crlf`, so `apps/frontend/runs.ps1` is correct as it is and converting it would corrupt it.

   The repository's own test asserts this property for `deploy` (`tests/ops/test_deploy_sh.py`), so this is a
   check on the transfer rather than on the tree. The exposure exists only until the user runs `git init`:
   `.gitattributes` already declares `* text=auto eol=lf`, which normalises everything on commit, but it is
   inert while there is no repository.

## On the droplet, as root (Tailscale SSH)

### 1. Env file and bootstrap (10 min, once)

```
lsb_release -a                      # 22.04 or 24.04 are both supported
install -d -m 0755 /etc/rada
cp /root/rada-src/deploy/env.example /etc/rada/env && chmod 0600 /etc/rada/env
$EDITOR /etc/rada/env
```
Set: `RADA_BOOTSTRAP_PROFILE=minimal`, `RADA_LOCAL_POSTGRES=1`, `RADA_SOURCE_DIR=/root/rada-src`,
`RADA_UNITS=rada-listener`, `RADA_LEGACY_UNIT=fmb-listener`, `RADA_LOG_FORMAT=json`,
`RADA_ENVIRONMENT=test-drive`. Leave the `RADA_DB_*_DSN` lines empty; the bootstrap fills them.

Two settings deserve a word. `RADA_ENVIRONMENT=test-drive`, not `production`: adapter selection reads that
value and refuses a fake where a fake would hide a missing control, so `production` plus the fake adapters
below would stop the API and worker from starting. Only the listener runs tonight and it selects no adapters,
so nothing breaks either way, but the honest label also keeps tonight's Sentry events out of the production
view. And the three adapter selections can all be `fake` (`RADA_SMS_GATEWAY`, `RADA_GEOCODER`,
`RADA_PAYMENT_SOURCES`): the ingest path needs none of them, and a fake needs no credentials.

```
bash /root/rada-src/deploy/bootstrap-droplet.sh
```
Minimal profile: Python 3.13 from deadsnakes, the `rada` user and `/opt/rada`, then `deploy/local-postgres.sh`
(a dedicated PostgreSQL 16 cluster, `16/rada` on 127.0.0.1:5433, started as `postgresql@16-rada`; the droplet's
`main` cluster serves other apps and the script never writes its config, restarts it or adds roles to it; the
admin role `rada_admin`, DSNs written into `/etc/rada/env`; the other four roles and the `rada` database come
from `radactl db init` in step 2, as on the managed cluster). The legacy
`fmb-listener` keeps running throughout; port 5027 is untouched until step 2.

Check: `pg_isready -h 127.0.0.1 -p 5433` says accepting; `systemctl is-active fmb-listener` says active;
`grep RADA_DB_ /etc/rada/env` shows five DSNs.

### 2. Deploy the new listener (5 min)

```
bash /root/rada-src/deploy/deploy.sh test-drive-1
```
What happens: the source is copied to `/opt/rada/releases/test-drive-1`, installed from the hashed lock (pip
reaches PyPI directly on this host; there is no egress firewall in the minimal profile), `radactl db init`
creates anything missing, `radactl db migrate` applies schema and procedures, the legacy `fmb-listener` is
stopped and disabled (its files stay in `/var/lib/fmb-listener`), `rada-listener` starts and the gate waits
for port 5027 and `/readyz` on 127.0.0.1:9101. If the gate fails, the script re-enables `fmb-listener` by
itself and exits 1.

Check:
```
bash /root/rada-src/deploy/deploy.sh health
journalctl -u rada-listener -o cat -n 20
```

### 3. Put the tracker in stock (2 min)

The IMEI is on the tracker label; the model is FMB140 or FMB150. Run as root after `set -a; . /etc/rada/env; set +a` so the
role DSNs are set; `R=/opt/rada/current/.venv/bin/radactl`.

Every `devices` command needs `--actor`, the staff user it runs as: the procedures check that user's permission
and the audit log names it. No real staff user exists before go-live, so the drive passes the bootstrap staff
user from `db/CONTRACT.md` explicitly. It is disabled before billing starts (`billing-runs.md` A); after that,
`A` is your own staff id.
```
set -a; . /etc/rada/env; set +a
R=/opt/rada/current/.venv/bin/radactl
A=00000000-0000-4000-8000-000000000001
$R devices add --actor "$A" <IMEI> --model FMB140 --plate <PLATE>
$R devices rejected --actor "$A"          # a tracker knocking before its row exists shows here
$R devices list --actor "$A"
```
A wrong check digit raises `imei_check_digit`; fix the IMEI. Within one reconnect cycle (the tracker retries
every 30 to 120 s) the journal shows `IMEI <imei> accepted` and then `ACK n record(s)`.

### 4. Drive, and watch (the drive)

```
journalctl -u rada-listener -o cat -f | jq -c 'select(.msg|test("ACK|rejected|dropped"))'
curl -s 127.0.0.1:9101/metrics | grep -E 'rada_listener_(records_total|sessions|parse_errors_total)'
$R devices positions --actor "$A" <IMEI> --hours 2
$R devices list --actor "$A"
```
Expected: one position every 10 to 60 s while moving (per the tracker profile), ignition (IO 239) flips to 1
and back to 0, `rada_listener_sessions` is 1, `parse_errors_total` stays 0. A command round trip:
```
$R devices send --actor "$A" <IMEI> getinfo --wait 90
$R devices commands --actor "$A" <IMEI>
```

Fallback when `radactl devices` is unavailable: the same procedures through psql as `rada_api`, the role
`radactl` uses, with the actor `$A` from step 3:

| Need | Call |
|---|---|
| add to stock | `psql "$RADA_DB_API_DSN" -c "select devices.add_to_stock('$A', '<IMEI>', 'FMB140', null, '<PLATE>')"` |
| rejected | `psql "$RADA_DB_API_DSN" -c "select * from devices.list_rejected('$A')"` |
| devices | `psql "$RADA_DB_API_DSN" -c "select imei, online, last_seen, peer from devices.list_devices('$A', '{}')"` |
| positions | `psql "$RADA_DB_API_DSN" -c "select time, lat, lon, speed, io->>'239' as ignition from telemetry.positions_for_device('$A', '<IMEI>', now() - interval '2 hours', 200)"` |
| send | `psql "$RADA_DB_API_DSN" -c "select devices.enqueue_command('$A', null, '<IMEI>', 'getinfo', 'test-drive')"` |
| commands | `psql "$RADA_DB_API_DSN" -c "select id, status, response from devices.list_commands('$A', '<IMEI>', 5)"` |

### 5. Roll back to the legacy listener (1 min, if needed)

```
bash /root/rada-src/deploy/deploy.sh rollback
```
With no previous Rada release recorded, `rollback` stops `rada-listener` and re-enables `fmb-listener`
(`RADA_LEGACY_UNIT`), then checks port 5027. The tracker reconnects on its own and the legacy dashboard
resumes. Data already in PostgreSQL stays there; the legacy files are exactly as they were.

## When it fails

| Symptom | Likely cause | Do |
|---|---|---|
| `bootstrap-droplet.sh` stops at the OS check | not Ubuntu 22.04 or 24.04 | report the `lsb_release` output; do not continue |
| `deploy.sh` stops at `requirements.lock is missing` | lock not generated or source dir incomplete | `radactl ops lock` on the laptop, re-copy |
| pip hash mismatch or "no matching distribution" | lock older than `pyproject.toml`, or Python is not 3.13 | regenerate the lock, re-copy; `python3.13 --version`; never install without hashes |
| `deploy.sh` stops after "checking /etc/rada/env" with `FAIL <KEY>: ...` lines | a key in the env file is malformed, misspelt, missing or invalid (the lines name keys, never values) | fix each named key in `/etc/rada/env` and never paste the file anywhere; `/opt/rada/releases/test-drive-1/.venv/bin/radactl ops env-check` re-checks it; then deploy again |
| `radactl db init` fails with authentication | DSNs not written or `pg_hba` differs | `grep RADA_DB_ /etc/rada/env`; `sudo -u postgres psql -p 5433 -c '\du'` |
| `radactl db init` says "this admin cannot alter ...: PostgreSQL 16 needs the ADMIN option" | the roles were made by hand or by an older `local-postgres.sh` | re-run `bash /root/rada-src/deploy/local-postgres.sh` (it grants them to `rada_admin` with that option), then deploy again |
| `radactl db migrate` fails | migration problem | read the named file in the error; the legacy listener is still running, nothing was switched yet |
| gate fails, auto-rollback to `fmb-listener` | listener could not start or reach Postgres | `journalctl -u rada-listener -n 50`; check `RADA_DB_LISTENER_DSN`; `pg_isready -h 127.0.0.1 -p 5433` |
| tracker never shows in the journal | wrong IMEI in stock, or tracker still pointed elsewhere | `$R devices rejected --actor "$A"`; `ss -tlnp 'sport = :5027'` |
| ACK lines but `positions` empty | records rejected (clock) | `rada_listener_rejected_records_total` in metrics; tracker time more than 5 min ahead of the server |
| the droplet feels slow | 2 GB shared with Business Central | `free -m`; two PostgreSQL clusters run: Rada's (`shared_buffers` a 32nd of RAM) and `main`; stop the test early rather than starve the other app |

## After the drive

- `deploy.sh health`, then leave the new listener running or roll back; either state is safe overnight. Leaving
  it running means the legacy dashboard stays frozen until rollback.
- Record the timings and surprises in `docs/ops/drills.md` (this is the first live drill).
- Put `/etc/rada/env` into the break-glass kit (it now holds the five database passwords).
