# External monitors

Two services watch Rada from outside the droplet, because anything running on the droplet cannot report that
the droplet is gone. Both are free tiers. Decisions: ADR-0021 (metrics and dead-man's switches), ops README
must-be-true items 1 and 2.

## healthchecks.io (dead-man's switches)

Every scheduled job and every long-running loop pings a check at start, success and failure
(`rada.ops.health.ping`, `aping`, `job`, `heartbeat`). A missed ping is itself the alert, so a process that
dies silently is detected without any metric. One project, one ping key in `RADA_HEALTHCHECKS_PING_KEY`;
slugs are the table below, created with "slug" URLs enabled.

| Slug | Pinged by | Period | Grace | Alerts |
|---|---|---|---|---|
| `listener-heartbeat` | `rada-listener` loop every 60 s | 5 min | 5 min | developer, second person |
| `worker-heartbeat` | `rada-worker` loop every 60 s | 5 min | 5 min | developer, second person |
| `canary` | `rada-canary.timer` every 5 min | 10 min | 10 min | developer, second person |
| `nightly-backup` | `rada-backup.timer` 00:30 UTC | 1 day | 2 h | developer, second person |
| `restore-drill` | `rada-restore-drill.timer` monthly | 32 days | 2 days | developer |
| `sms-budget` | `rada-sms-budget.timer` every 5 min (fail at 50 % OTP share) | 10 min | 10 min | developer, second person |
Integrations: SMS and Telegram to the developer, SMS to the second person for the rows marked. A check that
has never been pinged is created paused, so a slug in this table without an implementation does not page.

The worker's scheduled jobs have no check of their own. `rada.worker` sits below `rada.ops` and holds no ping
key, so each job reports through Prometheus instead (`docs/ops/alerts.md` rules 10 and 35 to 39: a part down, a
loop or job failing, a job overdue by its own schedule). The whole process is still a dead-man's switch,
`worker-heartbeat`, pinged by `run_worker` in `rada/ops/processes.py`. This replaces the per-job slugs
(`operating-day-rollover`, `nightly-hesabu`, `invariant-check`, `retention-and-partitions`,
`expected-takings-refresh`, `invoices-monthly`, `reversal-watch`); delete any of them already created.

## UptimeRobot (reachability from the internet)

| Monitor | Type | Target | Interval | Notes |
|---|---|---|---|---|
| Rada listener TCP | Port | `<reserved IP>:5027` | 1 min | the one monitor that matters for ingest; keyword monitors cannot see a binary protocol |
| Rada API health | HTTPS keyword | `https://api.radatrack.veripay.ke/healthz`, expect `"status":"ok"` | 1 min | `/readyz` is 404 from outside on purpose (`deploy/nginx/rada-api.conf`), so the public monitor uses `/healthz` |
| Rada API certificate | SSL expiry | same host | daily | the droplet's certbot timer renews it; this catches a failed renewal |
| Owner web health | HTTPS keyword | `https://radatrack.veripay.ke/api/health/live`, expect `"status":"ok"` | 1 min | on MochaHost; a failure with the API monitor green is the cPanel app (Setup Node.js App, its `stderr.log`) |
| Staff web health | HTTPS keyword | `https://office.radatrack.veripay.ke/api/health/live`, expect `"status":"ok"` | 1 min | the same, for the office app |
| Owner and staff web certificates | SSL expiry | `radatrack.veripay.ke`, `office.radatrack.veripay.ke` | daily | cPanel AutoSSL renews them while their DNS points at MochaHost; a failure is cPanel, SSL/TLS Status, Run AutoSSL |
| Droplet ICMP | Ping | reserved IP | 5 min | only to distinguish "host down" from "service down" |

Alert contacts: developer SMS and Telegram, second person SMS, both after one failed check (1 min) to avoid a
5-minute blind spot during ingest.

## What is deliberately not monitored from outside

- `/metrics` and `/readyz` on 9101 to 9103: loopback only, scraped by Alloy (ADR-0021).
- The managed database: DigitalOcean's own alert policy covers disk, CPU and connection count; add the 70 %
  disk policy and send it to both people.
- The legacy `fmb-dashboard` on the shared droplet: not part of Rada.

## Setting up a new check

1. Add the slug to the table above with its period and grace.
2. Create it in healthchecks.io with the same slug, paused.
3. Wire the ping: `async with job("<slug>", metrics=metrics):` for a job, `heartbeat("<slug>")` for a loop.
4. Unpause it once the first real ping arrives, and add the runbook link in `docs/ops/alerts.md`.
