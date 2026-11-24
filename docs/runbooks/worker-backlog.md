# Worker stalled or outbox backlog growing

Covers alerts 7, 8, 12, 35 to 40, 45, 52 and 53. The worker consumes `core.events` in order per aggregate and runs the scheduled
jobs. While it is behind, trips do not close, payments are not matched and alerts are not sent, but nothing is
lost: the outbox is durable and delivery is at least once with idempotent handlers.

## Symptoms

- `rada_outbox_oldest_pending_seconds` above 60 (alert 7 pages after two minutes of it).
- healthchecks `worker-heartbeat` missed.
- Payments arrive in the inbox but stay unmatched; trips stay live long after a vehicle has stopped.

## First checks

```
ssh root@100.119.171.20
systemctl status rada-worker --no-pager
curl -s 127.0.0.1:9103/readyz | jq .
curl -s 127.0.0.1:9103/metrics | grep -E 'rada_outbox_(backlog_events|oldest_pending_seconds)|rada_worker_events_total|rada_job_runs_total'
journalctl -u rada-worker -n 80 --no-pager -o cat | jq -c 'select(.level!="info")'
set -a; . /etc/rada/env; set +a
psql "$RADA_DB_WORKER_DSN" -c 'select * from core.events_backlog()'
```

| Observation | Meaning | Go to |
|---|---|---|
| unit inactive or restart looping | process cannot start | A |
| one consumer's backlog growing, others fine | a handler is failing on one event | B |
| every consumer behind, worker alive | throughput or database contention | C |
| every consumer's `oldest_pending` ageing together, worker alive, no errors | a long write transaction anywhere on the cluster holds the horizon | D |
| backlog flat and large, worker alive, no errors | consumer cursor stuck behind a poison event | B |
| a part at 0, a loop or job failing, a job overdue (alerts 35 to 39) | one part of the worker, not the outbox | E |

## A. Worker will not start

Same causes as the listener (`docs/runbooks/listener-down.md` section A): settings, DSN, bad release. The
worker is safe to leave stopped for minutes; it is not safe to leave stopped overnight, because the 03:00
rollover and hesabu jobs are missed.

## B. A handler is failing on one event

```
psql "$RADA_DB_WORKER_DSN" -c "select * from core.events_parked_list(null, 100)"
psql "$RADA_DB_WORKER_DSN" -c "select * from core.events_backlog()"
journalctl -u rada-worker -o cat | jq -c 'select(.event_id != null and .level=="error")' | tail
```
Do not peek with `core.events_claim`: it returns no rows while the worker holds the cursor, which looks like an
empty queue, and a claim under a new or misspelt name is refused (`consumer_unknown`). Read the error in
Sentry, grouped by release. A handler that keeps failing on one event parks it, and the consumer goes on
(ADR-0032, third amendment), so nothing is skipped and nothing needs a replay. `parked` in
`core.events_backlog()` counts what waits for an operator, and alert 40 fires while it is above 0. Fix the
cause, deploy, then release the event with `core.events_unpark` as `docs/runbooks/db-outbox.md` describes.
Never move a cursor by hand.

## C. Throughput or contention

```
psql "$RADA_DB_WORKER_DSN" -c "select count(*) from core.events"      # via a procedure once published
curl -s 127.0.0.1:9103/metrics | grep rada_job_seconds
```
Check whether a long job (retention, expected-takings refresh) is holding the loop, and whether the database
is slow for everyone (`docs/runbooks/database-full.md`). At MVP volumes a backlog of minutes means something
is stuck, not that the machine is too small.

## D. A long writer holds the horizon

A claim delivers only events below the oldest open write transaction in the whole cluster (ADR-0032), so one
long writer in **any** database on it, a restore drill, a migration, a manual `psql` session left in a
transaction, holds every consumer. Find it:
```
psql "$RADA_DB_ADMIN_DSN" -c "select datname, pid, usename, now() - xact_start as open_for, state, left(query, 60) as query
  from pg_stat_activity where backend_xid is not null order by xact_start limit 5"
```
- A `pg_restore` or `COPY` into `rada_drill_*`: the monthly drill is on the live cluster. Let it finish (it
  holds nothing once it commits), and set `RADA_DRILL_ADMIN_DSN` so the next one runs elsewhere
  (`docs/runbooks/restore.md` section B).
- A deploy's migrate: wait for it. One that holds the horizon for more than a few minutes is a finding for
  the db session (DB-11: every rada job keeps its transactions short).
- An `idle in transaction` session: the database ends it after 5 minutes; end it sooner with
  `select pg_terminate_backend(<pid>)` once you know whose it is.
The process roles cannot cause this for long: their statement and idle-in-transaction timeouts bound them.

`pg_stat_activity` shows another role's `backend_xid`, `xact_start` and query only to a superuser or a member
of `pg_read_all_stats`. Run the query as the cluster's admin role (`RADA_DB_ADMIN_DSN`), which holds it after
`db-managed-cluster.md` D (a local cluster's `rada_admin` is not a superuser either: run it there with
`sudo -u postgres psql -p 5433 -d rada`). Never grant it to `rada_owner` or a process role. Without it the view filters
every other session out and reports nothing holding the horizon while something is. Check once on a new
cluster: as the role you will use,
`select count(*) from pg_stat_activity where usename <> current_user and query <> '<insufficient privilege>'`
must be more than 0 while another role is connected (`docs/ops/dependencies.md`).

## E. A loop or job is down, failing or overdue (alerts 35 to 39)

```
curl -s 127.0.0.1:9103/metrics | grep -E 'rada_worker_loop_(alive|failures_total)|rada_job_(runs_total|last_success_timestamp_seconds|interval_seconds)'
journalctl -u rada-worker --since -1h --no-pager -o cat | jq -c 'select(.event == "worker.part_ended" or .event == "worker.loop.failed" or (.event == "worker.job" and .result == "fail"))'
grep RADA_WORKER_JOBS_OFF /etc/rada/env
```
- **A part at 0 (35).** Its task ended (`worker.part_ended` names it) or a loop missed its heartbeat.
  - A part that ends stops the whole process (`error: worker_part_ended: <names>`, exit 1), and systemd brings
    every part back in 3 s. A part that keeps ending is therefore a restart loop, alert 3.
  - A loop that only missed its heartbeat keeps the process up. `systemctl restart rada-worker` is safe at any
    time, because shutdown releases what it holds (ADR-0034 section 5).
  - If it happens again, the error on the log line is the cause: section A for settings, the code's owner for a
    fault.
- **A loop (36) or a job (37) failing.**
  - The log line carries the error code. A `db_busy` or a timeout is retried at the next interval, so
    repeated failures mean a code or data fault.
  - A failing daily job costs nothing until the next day.
  - A failing `payments.*` job holds money back: `docs/runbooks/money-invariant.md`.
- **A job overdue with no failures (38, 39).**
  - The job may never finish inside its step timeout (`worker_step_timeout_seconds`, 300 s); the log shows it
    starting and no result.
  - Or it may be switched off: `RADA_WORKER_JOBS_OFF` above, logged as `worker.jobs_off` at start.
- **Switching off one job while its fix ships.**
  - Add its name to `RADA_WORKER_JOBS_OFF` (comma-separated) and restart. An unknown name stops the start
    (`worker_jobs_off_unknown`), so a typo cannot pass silently.
  - Never switch off `payments.job_process_inbox` or `core.outbox_backlog` without telling the user. The first
    stops matching money; the second blinds alert 7.

## F. The trip engine refuses a vehicle (alert 45)

```
journalctl -u rada-worker --since -1h --no-pager -o cat | jq -c 'select(.event == "trips.engine_failed") | {vehicle_id, error}' | sort | uniq -c
```
- Each line names the vehicle and the error code. An error that is not a Rada error also carries its traceback
  on the same line.
- **One vehicle, the same code every time.** Its batch is refused on every attempt: an engine bug, or a batch
  over `trips.engine_apply`'s bounds. The runner sets it aside after each failure, so the rest of the fleet keeps
  moving, but this vehicle's trips stop and its fares stay `pending` until the cause is fixed.
- **Many vehicles.** A fault in the engine or in `trips.engine_apply` itself. Treat it as one request with every
  code seen.
- **A failure that does not repeat** (a deadlock, a statement timeout) clears by itself, which is why the alert
  needs more than 3 in an hour.
- **Do.** Put the vehicle ids, the codes and one traceback in a request to app (the engine, `rada/trips`) and db
  (`trips.engine_apply`), on the board. The fix ships as a release. The next pass then applies the batch, and the
  pending fares settle behind the cursor.
- **Never** move the engine's cursor, edit or delete a `trips.engine_states` row, or delete positions to get past
  the batch. Each of these loses trips and fares for good.

## G. Re-runs or route learning keep timing out (alerts 52, 53)

```
journalctl -u rada-worker --since -24h --no-pager -o cat | jq -c 'select(.error == "rerun_timeout") | {vehicle_id, day}' | sort | uniq -c
journalctl -u rada-worker --since -7d --no-pager -o cat | jq -c 'select(.error == "learning_timeout") | {tenant_id}' | sort | uniq -c
grep -E 'RADA_WORKER_(RERUN_DAY|ROUTE_LEARNING)_BUDGET_SECONDS' /etc/rada/env
```
- **What it costs.** Both are daytime work, because neither loses data or money overnight.
  - A vehicle-day over `RADA_WORKER_RERUN_DAY_BUDGET_SECONDS` (60 s) logs `trips.rerun_failed` with
    `error=rerun_timeout`. It stays as it was and goes to the back of the queue, so the trips and takings in its late
    records stay missing until it rebuilds. The rest of the queue keeps moving.
  - A tenant over `RADA_WORKER_ROUTE_LEARNING_BUDGET_SECONDS` (600 s) logs `trips.routes_failed` with
    `error=learning_timeout`. It keeps its last published routes, and the pass moves on to the next tenant.
  - A vehicle over `RADA_WORKER_ENGINE_VEHICLE_BUDGET_SECONDS` (50 s) logs `trips.engine_failed` with
    `error=vehicle_budget_exceeded`. It goes to the back of the engine's work list, so its new trips wait while
    the rest of the fleet keeps moving. Start-up refuses an engine budget above 55 s unless
    `RADA_WORKER_STEP_TIMEOUT_SECONDS` (300 s) rises with it: the budget plus 4 calls at 61 s must end inside a
    step.
- **The same day or tenant every time.** Its work is larger than the budget, for example a tracker that sent a long
  backlog for one day, or a tenant with many vehicles and runs.
  - Raise that budget in `/etc/rada/env`, then run `systemctl restart rada-worker`. The re-run budget goes up to
    600 and the learning budget up to 3600; start-up refuses a value above the cap. Each job's own timeout follows
    its budget.
  - If it still times out at the cap, it is a defect. Send app (`rada/trips`) a request on the board with the
    vehicle id and day, or the tenant id, and the line's `budget_s`.
- **Many days or tenants at once.** The database or the host is slow, not the work. A higher budget only makes each
  pass longer, so check sections C and D first.
- **The learning budget and the night.** No tenant starts after 02:00 UTC, but one that started just before then
  runs for its whole budget. A budget above 600 s can therefore keep the plan's CPU busy into operating hours,
  beside the trip engine. Keep it no higher than the largest tenant needs.
- **A timed-out tenant is not retried every night.** It comes round on the next pass over the list.
  - A night that stops at 02:00 UTC or at 500 calls carries on from that point the next night.
  - A worker restart starts the list again from the first tenant.
  - So with a deploy every day and a list longer than one night covers, the tenants at the tail are never reached.
    Look at a tenant's last `trips.routes_published` line before you assume it was learned last night.
- **Last resort.** While the fix ships, switch the job off as section E says (`trips.rerun_late_records` or
  `trips.learn_routes` in `RADA_WORKER_JOBS_OFF`), and tell the user. While `trips.rerun_late_records` is off, no
  vehicle's late records are folded in.

## Verification

```
psql "$RADA_DB_WORKER_DSN" -c 'select * from core.events_backlog()'   # oldest_pending falling
radactl canary run
```
Backlog returning to under 60 seconds and `rada_worker_events_total{result="ok"}` climbing.

## Follow-up

- Every poison event gets a test that reproduces it before the fix is deployed.
- If the backlog was caused by an outage elsewhere (SMS, Daraja), check the drain cap so a burst of stale
  alerts does not go out to owners: `docs/runbooks/sms-outage.md`.
