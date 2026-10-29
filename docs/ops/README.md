# Rada operations

Track B owns operability, observability, deployment, backups and drills: `deploy/**`, `.github/**`,
`docs/runbooks/**`, `docs/ops/**`, the Python modules `rada.ops.observability`, `rada.ops.metrics`,
`rada.ops.health`, `rada.ops.canary`, `rada.ops.drills`, their tests under `tests/ops`, and the `radactl ops *`
and `radactl canary *` subcommands. This file is the map. It opens with the two pre-mortems the hand-off asked
for, because every item in the ops backlog exists to make one of their mitigations true.

## Pre-mortems (the-fool, "find the failure modes")

The hand-off prescribed the mode (pre-mortem with second-order chains), so the skill's mode-selection question
was not asked. Both scenes were run before any ops code was written; the outcomes below are the design input,
and each ADR under `docs/adr/0020` to `0023` records which of these it answers.

### Pre-mortem 1: the developer is unreachable for a week

Scene: month two of the pilot, two SACCOs and nine single owners live, 60 trackers. The developer is in
hospital from a Monday; phone off, laptop at home. Nobody else has logged in to anything.

#### 1. Silent listener death, likelihood medium, impact high

Tuesday 02:10 the droplet reboots for a kernel update. nftables comes up before dnsmasq, so the egress set for
the managed Postgres host is empty; `rada-listener` starts, cannot connect, exits, and systemd restarts it every
3 s for five days. The 60 trackers buffer records in flash (good) and after roughly 72 h start overwriting the
oldest. The only alert destination is the developer's phone. Owners notice on Thursday when no 03:00 hesabu SMS
arrives; by Saturday two days of positions are gone for good.

- 1st order: no ingest, no trips, no alerts for five days.
- 2nd order: irreversible data loss once tracker flash wraps; invoices for the month are disputed.
- 3rd order: the SACCO that championed Rada tells the others "it just stopped"; churn.

Root assumption that was wrong: "the stack restarts itself and I will see the alert".

#### 2. Prepaid balance exhausted, likelihood high, impact medium

Wednesday the SMS gateway prepaid balance hits zero after a normal week of hesabu SMS. OTP sends fail, so no
owner can sign in; no-payment alerts queue in the outbox and the backlog alert fires, to the developer's phone.
The top-up needs the gateway dashboard login, which only the developer has.

- 1st order: owners locked out; alerts not delivered.
- 2nd order: outbox backlog grows; when the balance is restored a burst of stale alerts goes out at once (the
  storm the plan already fears), unless the backlog is drained with a cap.
- 3rd order: owners learn that the alerts are unreliable and stop reading them.

Same shape for every prepaid or expiring dependency: domain registration, DigitalOcean card charge, Spaces,
the Daraja app credentials, Sentry and Grafana free-tier quotas, healthchecks.io check count.

#### 3. Resource exhaustion nobody answers, likelihood medium, impact medium

The managed Postgres disk passes 70 % on Thursday (raw packets for 60 trackers at 1 record every 10 s plus
three months of raw retention); the 70 % alert reaches one phone. At 95 % DigitalOcean puts the cluster in
read-only mode. `ingest_batch` fails, the listener stops ACKing (correct), trackers buffer, and the week ends
as in failure 1. On the droplet itself journald and Caddy logs grow unbounded, and nightly dumps accumulate
under `/var/backups` because the upload step failed quietly.

#### 4. A deploy that passes the gate but breaks the product, likelihood medium, impact high

Friday 16:00 the developer deploys. `/healthz` answers, so the gate passes, but a new required setting is
missing from `/etc/rada/env` and every `POST /auth/otp/send` returns 500. The developer leaves and is
unreachable from Monday. Nobody can roll back because `deploy.sh` has no `rollback` entry point and the
previous release directory name is in the developer's head.

Root assumption: "alive means ready".

#### 5. The break-glass kit cannot be used, likelihood medium, impact high

The second person opens the sealed envelope: an SSH private key, a DigitalOcean recovery code and a database
password. No hostname or port, no note that SSH is key-only, no mention that the firewall drops everything but
the allowlist, no one-page "what to run first". They spend a day on SSH and give up.

#### Early warning signs

| Signal | Predicts | Check |
|---|---|---|
| Alert destinations table has one row | 1, 2, 3 | now, and on every new alert rule |
| A runbook step says "ask the developer" or uses a command not in `radactl` | 4, 5 | every runbook review |
| The second person has never run the rollback or the restore drill | 4, 5 | quarterly drill log in `docs/ops/drills.md` |
| `deploy.sh` gates on `/healthz` | 4 | CI test of the deploy script |
| No ledger of expiry and balance dates | 2 | monthly |
| Disk, backlog and SMS budget alerts without a runbook link | 3 | `docs/ops/alerts.md` review |

#### Mitigations

| Failure | Mitigation | Effort | Risk left |
|---|---|---|---|
| 1 | Every critical alert routes to two people (developer: SMS and Telegram; second person: SMS) with escalation after 30 min unacknowledged; the listener has a heartbeat check in healthchecks.io so "no scrape" is itself an alert; dnsmasq and nftables ordering fixed by unit dependencies and verified by the rebuild drill; "restart loop" alert (five restarts in ten minutes) | Low | Low |
| 2 | Balance and quota gauges with alerts at 20 % remaining to both people; a dependency ledger with who can act and how; the second person holds a payment method for SMS top-up; outbox drain cap after an outage | Low | Medium (depends on gateway API exposing balance) |
| 3 | Retention and partition jobs on a timer with healthchecks pings; DigitalOcean DB alert policy at 70 % to both people; journald `SystemMaxUse`, Caddy log rotation; nightly dump uploads then prunes locally; `partition_status` alert when headroom < 2 months | Low | Low |
| 4 | `/readyz` checks database, required settings and adapters; `deploy.sh` gates on it and rolls back automatically; `deploy.sh rollback` as an explicit one-liner; the canary runs right after deploy and pages on failure; the rollback runbook names the exact command | Medium | Low |
| 5 | Break-glass kit is a documented bundle (`docs/runbooks/break-glass.md`): contents list, host and port, firewall note, first ten commands, rehearsed once before go-live and quarterly; use is logged (SSH login alert, audit row) | Low | Low |

#### Inversion

Guaranteed failure if: (a) all alerts route to one phone; (b) any required manual step needs the developer's
laptop or memory; (c) the top three faults (process restart loop, egress firewall ordering, disk) have no
automatic recovery or second responder. Today all three conditions exist. The ops backlog removes them in this
order: alert routing, readiness gate and rollback command, runbooks and break-glass rehearsal, retention and
disk alerts.

### Pre-mortem 2: the droplet is rebuilt from scratch

Scene: Saturday 09:00, the droplet is gone. Cause does not matter: a DigitalOcean region incident, an account
compromise that forces a destroy-and-rebuild, or a deliberate rebuild after a suspected intrusion. The managed
Postgres cluster is intact.

#### 1. The rebuild takes three days, likelihood high, impact high

The old droplet was configured by hand over weeks: users, Python 3.13 from a PPA, Caddy from its apt repo,
dnsmasq with nftables sets, SSH hardening, journald limits, the env file. The new one is built from memory and
search results. Each missing piece is found when something fails. Trackers buffer about 72 h; the rebuild
finishes on Tuesday; one to two days of positions are lost per vehicle.

#### 2. The trackers point at a dead IP, likelihood high, impact high

The 60 trackers were configured with the droplet's IP `164.90.218.101`. A new droplet gets a new IP. Every
tracker must be reconfigured by SMS command (`setparam 2004:<ip>`) or through FOTA WEB, one by one, while
some are powered off in parked vehicles. This alone takes a week and some trackers are never recovered
without a site visit.

#### 3. Secrets died with the box, likelihood high, impact high

`/etc/rada/env` existed only on the droplet: Daraja consumer key and secret, the SMS gateway key, the three
process role passwords, the Sentry DSN, the healthchecks ping key, the backup encryption key. Daraja
credentials take days to re-issue through the Safaricom portal and the C2B URLs must be re-registered per
shortcode. Backups in Spaces are encrypted with a key that no longer exists anywhere.

#### 4. The new droplet cannot reach the database, likelihood medium, impact medium

The managed cluster's trusted sources list the old droplet's IP. Connection refused looks like a code problem
and costs half a day before someone looks at the DigitalOcean database firewall.

#### 5. The rebuild is itself the compromise, likelihood low, impact high

Under time pressure the rebuilder installs from a copied-and-pasted command, skips the egress allowlist "to
get it working", installs packages without hashes and leaves SSH password login on. If the original cause was
an intrusion, the attacker's foothold is rebuilt with it.

#### Early warning signs

| Signal | Predicts | Check |
|---|---|---|
| `bootstrap-droplet.sh` has never run on a fresh VM | 1, 5 | before go-live, then quarterly |
| Trackers configured with a droplet IP, not a reserved IP or hostname | 2 | inventory check at commissioning |
| `/etc/rada/env` not mirrored in the break-glass kit, or kit older than the env file | 3 | on every env change |
| Database trusted sources list an IP instead of a droplet tag | 4 | bootstrap checklist |
| Restore drill never run or last failed | 3 | monthly healthchecks check |

#### Mitigations

| Failure | Mitigation | Effort | Risk left |
|---|---|---|---|
| 1 | `deploy/bootstrap-droplet.sh`: idempotent, runs on a fresh Ubuntu 24.04 image to a working, hardened host in one invocation; a timed rebuild drill on a throwaway droplet before go-live with the result in `docs/ops/drills.md` (target: 60 minutes to first ACK) | Medium | Low |
| 2 | A DigitalOcean reserved IP assigned from day one and used in every tracker profile; the reserved IP moves to the new droplet in seconds; `setparam 2004` is pushed to any tracker still on the old IP as part of commissioning parity | Low | Low |
| 3 | The break-glass kit holds an encrypted copy of `/etc/rada/env` and the backup private key, rotated on every change; hostname kept stable so Daraja URLs need no re-registration | Low | Low |
| 4 | Database trusted sources use the droplet tag `rada-prod`, not an IP; the bootstrap checklist's last step is `radactl ops readyz` against the live cluster | Low | Low |
| 5 | Bootstrap refuses to continue without the firewall; apt sources use pinned keyrings; `deploy.sh` installs only with `--require-hashes`; SSH is key-only before any other service starts | Low | Low |

#### Inversion

Guaranteed failure if: (a) trackers are bound to an IP that dies with the droplet; (b) secrets exist only on
the droplet; (c) the bootstrap script has never been executed on a fresh machine. (a) is true today (the
legacy listener is on the droplet's own IP). (b) is true today. (c) is true until the drill.

## What the ops track must make true

Numbered so runbooks, ADRs and the status file can cite them.

1. **Two responders.** Every critical alert reaches the developer (SMS and Telegram) and the second person
   (SMS), with escalation after 30 min unacknowledged. No alert without a runbook link. Backlog 7,
   `docs/ops/alerts.md`.
2. **Self-detection before customers.** Listener heartbeat, canary every five minutes, invariant and backlog
   gauges, restart-loop alert. Backlog 2, 3, 6.
3. **Ready means ready.** `/readyz` checks database, required settings and adapters; the deploy gate and the
   canary use it. Backlog 3, 4.
4. **One-command rollback and restore** that the second person can run from a runbook, rehearsed quarterly.
   Backlog 4, 5, 8.
5. **The droplet is disposable.** Reserved IP, idempotent bootstrap drilled on a throwaway droplet, every
   config file in the repo, database access by droplet tag. Backlog 4, 9.
6. **Data outlives the droplet.** Managed Postgres PITR plus nightly encrypted dump to Spaces with 30-day
   retention, monthly restore drill with row counts asserted. Backlog 5.
7. **Exhaustion is bounded.** Retention jobs, journald and Caddy caps, disk alert at 70 %, SMS budget breaker
   and balance alerts, outbox drain cap after an outage. Backlog 2, 7.
8. **Dependency ledger.** Every expiring or prepaid dependency with its date, the person who can act, and how.
   `docs/ops/dependencies.md`.
9. **Supply chain pinned end to end.** SHA-pinned actions, hashed lockfile, pinned apt keyrings, egress
   allowlist with PyPI and GitHub open only during deploy. Backlog 4, ADR-0023.
10. **Secrets survive the box.** `/etc/rada/env` and the backup key mirrored in the break-glass kit, rotated on
    change. `docs/runbooks/break-glass.md`.

## Map of ops documents

| Topic | Where |
|---|---|
| Log fields and conventions | `docs/ops/logging.md` |
| Metrics, names and the listener collector | `docs/ops/metrics.md` |
| External monitors (UptimeRobot, healthchecks.io) | `docs/ops/monitors.md` |
| Alert rules, thresholds and routing | `docs/ops/alerts.md` |
| Grafana dashboards (JSON) | `docs/ops/dashboards/` |
| Client country for detection (GeoIP) | `docs/ops/geoip.md` |
| Dependency ledger | `docs/ops/dependencies.md` |
| Drills and their results | `docs/ops/drills.md` |
| ADRs: logging format 0020, metrics backend 0021, backup strategy 0022, egress policy 0023 | `docs/adr/` |
| Deployment: bootstrap, deploy, units, Caddy, firewall, Grafana Alloy, Nominatim | `deploy/` |

ADR numbers 0020 to 0023 were chosen so that 0015 to 0019 stay free for the adapters and security tracks,
which started in parallel; gaps in ADR numbering are intentional.

## Runbooks

Each one is symptoms, first checks, fix, verification, follow-up. Every paging alert in `alerts.md` links to
one of these; a page without a runbook is a defect.

| Runbook | When |
|---|---|
| `docs/runbooks/first-test-drive.md` | putting one real tracker on the new listener for the first time |
| `docs/runbooks/listener-down.md` | ingest stopped, silent, slow to ACK, or dropping frames (alerts 1 to 6) |
| `docs/runbooks/worker-backlog.md` | worker stalled or the outbox is growing (7, 8, 12) |
| `docs/runbooks/canary-failure.md` | the synthetic end-to-end check failed (16) |
| `docs/runbooks/database-full.md` | database or droplet disk filling, partitions short (17 to 19) |
| `docs/runbooks/money-invariant.md` | the inbox and payment figures disagree (10) |
| `docs/runbooks/billing-runs.md` | tenant billing: periods, Rada's own money, the daily reconciliation (46 to 49) |
| `docs/runbooks/daraja-outage.md` | M-Pesa callbacks delayed or the inbox broken (11) |
| `docs/runbooks/sms-outage.md` | SMS failing, credit out, or a volume storm (13 to 15, 29) |
| `docs/runbooks/tracker-silent.md` | one vehicle has stopped reporting (9) |
| `docs/runbooks/rollback.md` | undo a release (22, 23) |
| `docs/runbooks/restore.md` | restore the database, PITR or dump (20, 21) |
| `docs/runbooks/rebuild-droplet.md` | the droplet is gone or must be rebuilt |
| `docs/runbooks/break-glass.md` | the second person is acting alone (30) |
| `docs/runbooks/sim-swap-takeover.md` | an account takeover is suspected |
| `docs/runbooks/commissioning.md` | fitting and accepting a tracker |
| `docs/runbooks/developer-setup.md` | a working machine, tests and the pre-commit hook |
| `docs/runbooks/db-partition-maintenance.md` | partition faults (owned by the database session) |

## Dashboards

`docs/ops/dashboards/ingest.json` and `platform.json` import into Grafana Cloud (Dashboards, New, Import,
paste the JSON, pick the Prometheus data source). Headline numbers are stat tiles, trends are time series, no
panel has two y-axes, and green, yellow and red appear only as threshold states, never as series colours.
Ingest answers "are records arriving and being acknowledged"; platform answers "is the worker keeping up, is
the money pipeline healthy, is the host comfortable".

## Wiring a process

Every process calls `configure` first, builds one `Metrics`, one `Health`, and starts the loopback `OpsServer`.
Nothing here imports the process's domain code.

```python
from rada.ops.observability import configure
from rada.ops.metrics import DbPoolCollector, ListenerCollector, Metrics
from rada.ops.health import Health, OpsServer, job

obs = configure("listener")
metrics = Metrics("listener", release=obs.release)
listener = Listener(store, limits, host, port, hooks=metrics.listener_hooks())
metrics.registry.register(ListenerCollector(listener))
metrics.registry.register(DbPoolCollector(db))
health = Health("listener", db=db)
ops = await OpsServer(health, metrics, host=s.ops_host, port=s.ops_port).start()

async with job("nightly-hesabu", metrics=metrics):
    await run_hesabu()
```

Ports: listener 9101, api 9102, worker 9103, set by each unit's `Environment=RADA_OPS_PORT=`. The Grafana
Alloy scrapes the three on loopback. The API also mounts `rada.ops.health.router(health)` on its own port so
`deploy.sh`, Caddy and UptimeRobot see `/healthz` and `/readyz` there.

## Local commands

```
.venv/Scripts/python -m pytest -q tests/ops          # ops tests only
.venv/Scripts/radactl ops readyz                     # readiness of the local database with each role
.venv/Scripts/radactl ops backup --dir .local/backups
.venv/Scripts/radactl ops restore-drill --dir .local/backups
.venv/Scripts/radactl canary run --listener-port 5027
.venv/Scripts/radactl ops lock                       # regenerate requirements.lock (uv pip compile --universal --generate-hashes)
```

Nothing under `deploy/` or `rada.ops` is ever pointed at the production droplet from a development machine;
drills run on localhost or a throwaway droplet.
