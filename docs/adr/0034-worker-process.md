# ADR-0034: The worker is one process of supervised loops and scheduled jobs over domain services

## Status

Accepted, 2026-10-23 (worker session). Builds on ADR-0015 (adapter errors), 0020 to 0023 (logs, metrics, process
shape), 0029 and 0031 (trip engine), 0030 (money), 0032 (outbox order), 0033 (alerts). Code in `apps/api/rada/worker/`,
tests in `apps/api/tests/worker/`. The process runs as `radactl worker run` under `deploy/systemd/rada-worker.service`
(`RADA_OPS_PORT=9103`, `TimeoutStopSec=15`).

## Context

Everything the worker does already exists as stored procedures and typed wrappers, each of them tested alone:
detecting trips, processing the payments inbox, the alert rules, the notification send protocol, the outbox, and
the housekeeping jobs. What was missing is the process that runs them. It has to run them on time and keep running
when a dependency fails. It must never double-send an SMS or lose an event, and an operator must be able to see
that it is healthy. It runs on one small droplet beside the listener and the API, with the `rada_worker` role
(statement timeout 60 s, idle in transaction 300 s).

## Decision

### 1. Layers

- **Domain services** (owned by the domain modules, no loop, no metrics): each exposes
  `run_once(...) -> <Run>`, a frozen dataclass of counts plus `more` (the batch was full: call again now). One
  failing item (a vehicle, a notification) is counted and logged inside and never raised. A whole-step failure
  raises `RadaError` or an adapters error. Each takes an injected clock, a `stop: asyncio.Event` checked between
  items, and plain parameters, never `Settings`.
  - `rada.trips` trip runner (app): `TripRunner.run_once(limit, concurrency, stop)`. Per vehicle:
    `engine_state_get`, `positions_since` from the cursor, `engine.run` with the tenant's `zone_set_for_engine`,
    then `EngineStore.apply`. One batch per vehicle per call, a vehicle at most once per call. The work list
    (`trips.engine_work_list`, filed by app with db) is ordered by when each vehicle was last served, and names the
    device segment to read (`imei`, `after`, `until`), because the cursor belongs to the vehicle and the positions to
    the device.
  - `rada.alerts` sender (adapters): `run_once(worker_name, limit, lease_seconds, stop)` over `Notices` and the
    composed gateway, with `rada.alerts` templates turning `(template, params)` into SMS text.
  - `rada.payments` intake (app): one parse-and-mark step that the deferred webhook will call too, and the stuck-inbox
    sweeper on `payments.inbox_stuck_list`.
  - Job wrappers (app) for `core.job_prune_events`, `telemetry.job_ensure_partitions`, `job_apply_retention`,
    `partition_status` and `devices.job_prune_rejected`, beside the existing `PaymentsJobs`, `AlertsJobs` and
    `EngineStore` jobs.
  - `rada.core.outbox.Outbox` (worker): register, claim, ack, park and the retry channel (outbox steps 2 and 3).
- **The worker** (`rada.worker`, in the import-linter layer beside `rada.api`, above the domain modules) owns
  timing, supervision, shutdown, metrics, readiness and composition. Its pieces:
  - `Scheduler` runs `Job`s;
  - `Loop` runs a `run_once` repeatedly;
  - `Consumer` drains one outbox consumer;
  - `Supervisor` starts them, answers the readiness check and stops them;
  - `compose(settings, db, metrics)` is the composition root and the only place adapters are built.
  - The process main is `run_worker()` in `rada/ops/processes.py` (ops), as for the listener: `rada.worker` sits
    below `rada.ops`. `run_worker` configures observability, opens the pool and calls `compose`, then serves the
    ops server. ops' `Metrics` reaches the worker through a structural Protocol, never an import.

### 2. Scheduled jobs

A `Job` has a name, a schedule (`Every(seconds)` or `Daily(hour, minute)` in UTC; Nairobi has no DST, so 00:30 UTC
is always 03:30 local), jitter, a timeout, optional `repeat_while` (call again at once while the result says the
batch was full, up to a cap), and an optional early retry. Each job runs in its own task, so one run at a time per
job and one failing job never delays another. A run is wrapped in its timeout. Its result:
- success: a `worker.job` log line with the counts and `rada_job_last_success_timestamp_seconds{job}`;
- a failure: a `worker.job` line with the error code. A transient failure (`RadaError.retryable`, or an adapter's
  `Temporary`) is retried early, at most 5 times, with backoff from 1 s doubling, jittered, and capped at 30 s and at
  the job's period. Anything else waits for the next run.

The frequent jobs' intervals and every window a job takes are settings (`worker_*` in `rada/core/settings.py`,
defaults equal to the procedures' own). The daily times are fixed in `rada/worker/jobs.py`. `RADA_WORKER_JOBS_OFF`
(a comma list of job names) switches jobs off, and an unknown name stops start-up.

A job that writes many rows must be bounded per call and scheduled with `repeat_while`. A long write transaction
holds the cluster-wide outbox horizon (ADR-0032), so every consumer stalls behind it, and the outbox-age alert can
page in the 03:10 to 04:10 Nairobi window, near the first trips. The bound is `PRUNE_PAGE` (10 000) a call, at
most 10 calls a run, and the rest waits for the next day:
- `core.job_prune_events`, `telemetry.job_prune_device_events`, `devices.job_prune_rejected`,
  `fleet.job_prune_place_cache`, `fleet.job_prune_learned_visits` and `identity.job_prune_login_events` repeat while
  a call deleted that many;
- `alerts.job_prune` deletes at most that many of each kind (notifications, reservations, reports) and repeats while
  any kind did, and `identity.job_prune_rate_limits` the same of hits and day budgets;
- `trips.job_refresh_expected_takings` is bounded tighter, by `STAMP_PAGE` (1 000) a call and at most
  `STAMP_REPEATS` (100) calls a run, the same 100 000 trips a night. From migration 0035, each stamped closed trip
  also holds its `trips.vehicle_days` row, and the call holds the placing pass's advisory lock, until it commits. On the
  plans seed, a 1 000-trip stamp holds them for 0.15 to 0.23 s warm and about 1 s cold; at 10 000 it was over 3 s.
  Each call republishes the cells, a read of the window and one row per tenant, route and band.

`telemetry.job_apply_retention` only detaches and drops whole partitions. A check asserts that no scheduled job holds a transaction for more
than a few seconds at seeded volumes.

Every scheduled job is idempotent; that is what makes the early retry and an overlap with a second worker safe:

| Job | Default | Why a repeat is harmless |
|---|---|---|
| `payments.job_process_inbox` | every 60 s | dedupe on `trans_id`; matcher under a try advisory lock |
| `payments.inbox_sweep` | every 5 min, repeated while the page was full and something was judged | a second mark is `RD409 inbox_state`, so a verdict is recorded once |
| `payments.job_invariants` | every 15 min | read only; failing checks set `rada_payments_invariant_ok{name}` to 0 |
| `alerts.job_trip_payment_alerts` | every 5 min | dedupe keys; serialised on an advisory lock |
| `alerts.job_tracker_silent` | every 5 min, repeated while a call considered 500; windows read from the staff rules (`alerts.rules_current`) on every run | a dedupe key per silence |
| `alerts.job_idle_at_terminus` | every 5 min, repeated while a call considered 200; thresholds read from the staff rules by the procedure | a dedupe key per wait (the trip that ended it); resolving is a no-op on a resolved alert |
| `alerts.job_notifications_sweep` | every 60 s, repeated while a count is 5000 | skips locked rows |
| `alerts.job_release_stale_sms_reservations` | every 5 min, 15 min window (F7) | releases each reservation once |
| `alerts.push_receipts` | every 5 min, 300 tickets sent 15 min to 24 h ago, asked 1000 at a time, repeated while the page was full and a receipt was kept | a receipt is kept once per ticket (repeat changes nothing); a ticket Expo has no receipt for yet stays due |
| `alerts.job_prune` | daily 00:40 UTC, keep 90 days, repeated while a kind's count is 10 000 | deletes terminal rows only |
| `trips.job_close_stale_trips` | hourly, 6 h | skips trips being written; a close is announced once |
| `trips.job_engine_behind` | every 5 min, 30 min, repeated while a call raised 100 | one alert per stall: `behind_alerted_at` is set where null in the raising statement and cleared once the engine catches up |
| `trips.rerun_late_records` | every 60 s, a page of 50 days that rested 2 min after their last late record, each within `worker_rerun_day_budget_seconds` (60 s), the call's timeout the page at its budgets plus 90 s, repeated while the page was full and a day was rebuilt | a day over its budget times out and is sent to the back of the list, as a failed apply is; each day tried counts in `rada_worker_items_total{loop="rerun"}` by outcome (`rebuilt`, `skipped`, `failed`, `timeout`), every series at 0 from the start; the apply checks the window's revision under the vehicle's locks, so a race is refused as `rerun_stale` or `engine_moved` and the day is listed again; a rebuilt trip that starts when a stored one did keeps its id |
| `trips.learn_routes` | daily 00:20 UTC, one tenant a call, each within `worker_route_learning_budget_seconds` (600 s), repeated while a tenant is waiting, up to 500 calls, none started from 02:00 UTC | routes equal to the newest set's publish nothing and queue no re-run; a version published meanwhile is `routes_stale` and learned again next pass; a tenant over its budget times out and the pass moves on; each tenant learned counts in `rada_worker_items_total{loop="route_learning"}` by outcome (`published`, `unchanged`, `stale`, `failed`, `timeout`), every series at 0 from the start |
| `trips.job_refresh_expected_takings` | daily 00:30 UTC, repeated while 1 000 trips were stamped, up to 100 calls | replaces the window; a stamped trip matches its cell, so the repeats converge |
| `core.job_prune_events` | daily 00:50 UTC, keep 7 days, repeated while 10 000 were deleted | keeps unacked and parked events |
| `telemetry.job_ensure_partitions` | daily 00:10 UTC, 3 months | creates only what is missing; exports `partition_status` |
| `telemetry.job_apply_retention` | daily 01:00 UTC, 13 and 3 months | drops by partition name |
| `devices.job_prune_rejected` | daily 01:10 UTC, 30 days, repeated while 10 000 were deleted | delete by age, oldest first |
| `fleet.job_prune_place_cache` | daily 01:20 UTC, repeated while 10 000 were deleted | deletes expired cells only |
| `telemetry.job_prune_device_events` | daily 01:30 UTC, the positions' 13 months, repeated while 10 000 were deleted | delete by age, on the positions' cut-off |
| `fleet.job_prune_learned_visits` | daily 01:40 UTC, keep 180 days (at least 30), repeated while 10 000 were deleted | delete by age, oldest first; a place's lifetime `visits` is kept |
| `identity.job_prune_rate_limits` | daily 01:50 UTC, keep 1 day, repeated while 10 000 hits or day budgets were deleted | delete by age; a hit older than a day counts in no window and a budget is read only on its day, so no live limit reopens |
| `identity.job_prune_login_events` | daily 02:00 UTC, keep 90 days (30 to 730), repeated while 10 000 were deleted | delete by age; the floor keeps the detector's 30-day look-back |
| `trips.build_rules_preview` | daily 02:10 UTC, one fleet a call, each within 20 min, repeated while a fleet is waiting, up to 200 calls | replays the seven operating days before today's under the proposal in force (`trips.rules_proposals`) in memory and saves it beside a copy of the trips as built; writes no trip, engine or threshold; a fleet with no zone set, a failure or over its budget is passed over until the next operating day; the newest seven previews per fleet are kept; each fleet counts in `rada_worker_items_total{loop="rules_preview"}` by outcome (`built`, `skipped`, `failed`, `timeout`), every series at 0 from the start |
| `core.outbox_backlog` | every 30 s | read only; sets `rada_outbox_backlog_events`, `rada_outbox_oldest_pending_seconds` and `rada_outbox_parked_events` |
| `billing.job_issue_invoices` | every 15 min, a page of 50, repeated while openings, decisions and set-asides filled it | the database decides what is due; an opening is `on conflict do nothing`, an invoice unique per boundary, and rows are taken `skip locked` |
| `billing.job_apply_receipts` | every 60 s, a page of 50, repeated while receipts, unwinds and set-asides filled it | a receipt is unique per payment; an unwind happens once |
| `billing.job_invoice_reminders` | every 30 min, a page of 50, repeated while 50 accounts were taken | `reminded_step` only moves forward, and a notice has a dedupe key |
| `billing.job_invariants` | every 15 min | read only; sets `rada_billing_invariant_failing{check}` over a fixed set of names |
| `billing.verify_pull` | every 5 min: each paybill's range pulled page by page (one attempt a page, no page asked for after 30 s, and a page not answered in 15 s cancelled; the ranges share the 30 s, quickest on the last run first, so one cut short goes last on the next run and one never reached goes first, and a paybill whose pull failed or whose page went unanswered goes after the rest on the next run, unless that run never asked it, so one that needs the whole 30 s cannot keep it from being asked again), then `billing.job_verify_receipts` repeated while 50 accounts filled its page, at most 10 calls | a line is stored once by TransID and the pulled-through mark only moves forward. A range that failed or was cut short keeps its old mark and is pulled again whole on the next run: no resume offset, an accepted restart that `statement_pull_late_30m` pages on if it never completes |

### 3. Loops

A `Loop` calls `run_once` again at once while `more`, else sleeps its idle interval, which a stop interrupts. A
failure is logged (`worker.loop.failed`, code only) and counted. A retryable failure backs off exponentially with
jitter (1 s to 30 s); any other failure sleeps the idle interval. The loop itself never dies on an `Exception`. Each
step has a timeout. Every step end stamps a heartbeat, and the loop is alive while its task runs and its heartbeat is
newer than its idle interval plus its step timeout. Each loop creates its bounded outcomes'
`rada_worker_items_total` series at 0 when it starts. Loops this round:
- `engine`, every 10 s: a work list of 100 vehicles, 4 at a time, and a page of up to 500 positions per vehicle
  (`worker_engine_page`, at most 1000, because each batch's engine run is synchronous on the event loop the sender
  shares). `more` needs a full page in which some vehicle advanced, so failing vehicles never keep the loop hot. A
  vehicle whose batch fails is set aside (`trips.engine_attempt_failed`) and goes to the back of the list, so
  vehicles that fail every time cannot starve the rest. A vehicle's batch has a budget
  (`worker_engine_vehicle_budget_seconds`, 50 s); one over it fails as `vehicle_budget_exceeded` and is set aside
  the same way. `compose.check` refuses a budget that, with the runner's 4 calls outside it (the work list, the
  engine, the tenant's zones and the set-aside) at the worker's command timeout, reaches the step timeout
  (`engine_vehicle_budget_exceeds_step_timeout`), or the step's cancel would skip the set-aside. An outage raises
  out of the pass, so the loop backs off
  instead of counting `failed` per vehicle. A tenant with no published zone set runs on an empty one
  (`compose.engine_zones`). Its outcomes are the runner's
  (`applied`, `state_reset`, `nothing_new`, `cursor_behind`, `failed`). The engine and sender bulkheads, 4 each,
  share the 8-connection pool with the jobs; connections are held per call, so at worst calls queue briefly on the
  5 s acquire;
- `sender`, every 5 s: a claim of 4 rows, 4 at a time, a lease of 120 s and a send deadline of 70 s. The claim limit
  is at most `concurrency × max(1, lease // ceil(deadline))`, the rule the sender enforces too, so a row late in a
  batch never loses its lease before `begin_send`. `compose.check` refuses, at start-up and in `radactl ops env-check`
  before a deploy (which prints the code alone), settings that break it, a lease
  less than 10 s longer than a send, a pass longer than the step timeout, and a stale-reservation window shorter
  than two sends;
- one `outbox:<consumer>` per consumer, every 2 s. This round there is `outbox:worker.places` (section 4). Its claim
  is at most `worker_step_timeout_seconds // 20` events (15 at the defaults), so a batch of bounded name lookups ends,
  and is acked, inside the step timeout. Start-up refuses a step timeout under 20 s.
Concurrency inside a step is a bound passed to the service (a bulkhead), never a process-wide lock.

### 4. Outbox consumers

`Outbox.register(start)` runs before a consumer's first claim, `head` for every business consumer (ADR-0032 third
amendment). `drain_once` hands events to handlers in order. When one event fails `max_attempts` times in a row it
parks it (`core.events_park`, error = the `RadaError` code, else the exception type in snake case, never the
message), which moves the cursor past it. The `Consumer` then logs `outbox.poisoned` at error level and counts
`rada_worker_outbox_parked_total{consumer}`. A transient failure (the same rule as the scheduler's) counts no attempt:
the `Consumer` raises it, so the loop backs off and the stream waits for the dependency instead of parking every
event the outage touches. Only the head event is ever tried, so a plain bound on transient failures would park one
event per bound for as long as an outage lasts. A *suspect* transient failure is different: the database answered
about the statement itself (statement timeout `57014`, lock timeout, deadlock, serialization failure, read from the
error's `detail.sqlstate`), so the event can be the cause. `max_suspect` (50) of them in a row on one event park it
with its code, about 25 minutes at the loop's backoff, so a slow event cannot hold the stream for ever. A lost
connection, a shutdown, too many connections or an adapter's `Temporary` is never suspect. A set stop ends a batch
before the next event and acks what was handled. Once a minute, a retry pass over `events_claim_unparked` ends each retried event with
`events_parked_done`, or parks it again; a transient failure ends the pass and leaves the rest in the retry channel,
except a suspect one, which parks that event again so it cannot block the channel.
Since outbox step 3 a claim by a consumer that never registered is `RD404 consumer_unknown`. Handlers act on one event or on current state, never on order across
transactions.

The first business consumer is `worker.places` (`rada/worker/places.py`, `PlaceLearner`), on `trips.trip_closed`:
- **What it counts.**
  - A close with reason `turned_back` is a `turn` and one with `long_stop` is a `stop`. Any other reason, and a close
    with no end point (a stale close), is passed over.
  - The handler computes the end point's cell (`cell_for`) and calls `fleet.learned_place_observe` with `at` =
    `ended_at`. The visit is keyed by the trip, so a redelivered event counts once.
- **The name.** It comes from the geocoder composed with the durable place cache (`geocoder.select` over
  `PgPlaceStore`), so a cell is looked up once for every tenant.
  - Each lookup is bounded at 10 s. With retries and the rate limiter, a lookup could otherwise outlive the 30 s
    handler timeout, which counts attempts and parks the event.
  - A geocoder failure or a timeout counts the visit unnamed, and no name is asked for the next 60 s, so an outage
    costs one timeout a minute rather than one per event. A later visit's name fills an unnamed place.
  - A name the database refuses (`name_invalid`) is dropped, and the visit is observed again once without it.
- **Failures.** A refusal (`trip_not_found`, a bad kind, cell or point) or a malformed payload fails as poison and
  is parked after `worker_outbox_max_attempts`. A database outage holds the stream.
- **Logs** carry the code and the event id, never a place name or coordinates.

Billing has no consumer until it exists in the database.

### 5. Process, readiness and shutdown

`run_worker`:
1. configures observability (`process = worker`);
2. opens the `rada_worker` pool (`statement_timeout_ms` from settings, so `command_timeout` is 61 s);
3. composes adapters: two SMS gateways on one `PgCostMeter(db)`, `sms.select(settings, meter=..., purpose="notice")`
   for notifications and `purpose="security"` for the old-number notice and security alerts (they may use the notice
   share's reserve; nothing else binds `security`), `payments.select(settings)` for the sweeper, and
   `geocoder.select(settings, store=PgPlaceStore(db))` for learned places;
4. builds services, jobs and loops, and starts the ops server on `RADA_OPS_PORT`;
5. serves until SIGTERM or SIGINT.
Startup never migrates.

`/readyz` is true only when the database answers and every loop and job task is alive. `/healthz` never touches
the database.

On a signal the supervisor sets `stop`, so no service starts a new item. In-flight work gets `RADA_WORKER_SHUTDOWN_SECONDS`
(10 s, and at most 10) to finish, and is then cancelled. Then the ops server (at most 1 s) and the pool (at most
3 s) close, within the unit's 15 s.

A part that ends while no stop is set (a bug, or a `BaseException` a loop does not catch) is logged
`worker.part_ended`, and `run_until` raises `PartEnded` naming it. `run_worker` then stops the other parts as on a
signal, and `radactl worker run` exits 1. systemd's `Restart=always` starts every part again 3 s later, instead of the
process living on with one part dead until a person notices.

Every interruption is safe by construction:
- an engine batch is one transaction;
- an outbox batch ends between events on a stop and acks what was handled; an event not yet acked (a handler still
  running when the grace ends) is delivered again;
- a notification cancelled before `begin_send` is requeued by the sweep;
- a notification cancelled after `begin_send` becomes `unknown` and is never resent;
- an open SMS reservation is released as spent by F7.

On a stop the sender hands back each row it claimed but has not begun, with `Notices.release(row)`
(`alerts.notification_release`):
- The row returns to the queue in its own place, with no attempt counted, no error recorded and its `not_before`
  unchanged, so another worker or the next start sends it at once. A retryable database error is retried, because a
  second release by the same claim is a no-op.
- A row the claim no longer holds as queued (begun, marked or claimed again) is left as it is and counted
  `skipped`.
- Any other failure counts `fault_release` (`rada_worker_items_total{loop="sender"}`, at 0 from start), and the
  row's lease lapses for the sweep to requeue.

### 6. Failure mode of each dependency

| Dependency | Fault | Behaviour |
|---|---|---|
| Postgres | down | every call fails as `DbUnavailable` within the acquire (5 s) or connect (10 s) bound. Loops and jobs back off; readiness fails; the process stays up and recovers when the pool reconnects |
| Postgres | silent socket | `command_timeout` (61 s) ends the call as `DbUnavailable` and terminates the connection |
| Postgres | busy (deadlock, serialization, lock timeout) | `DbBusy`, retried with backoff; the procedures are idempotent |
| SMS provider | slow, 5xx on POST, timeout | adapters bound each attempt (15 s) and call (55 s). A 5xx or timeout is `Indeterminate`, so `unknown`, never resent. The sender's own deadline is `unknown` too |
| SMS provider | refuses or has no balance | `failed`, or `parked` with its `retry_after` |
| SMS meter (Postgres) | down | `MeterUnavailable`: `parked` with its `retry_after`, counting no attempt (the platform's condition, not the message's) |
| Payment source | none at run time | parsing is pure; nothing outbound in the sweeper |
| Geocoder | slow, down, rate-limited | each lookup bounded at 10 s; a failure or timeout counts the place unnamed and no name is asked for 60 s; the places batch fits the step timeout (section 3) |
| Place cache (Postgres) | down or slow (2 s bound) | the lookup falls through to the provider uncached (`place_store_unavailable` warning) |
| Clock | n/a | injected everywhere; the scheduler sleeps on an injected sleeper |

### 7. What is deliberately not here

- No cross-process lease per vehicle. Two workers stay correct, because `engine_apply` locks the state row, a batch
  at the stored cursor is a repeat, and a retreating cursor is refused. The failure tests show it. One worker is
  the deployment.
- No in-process queue between loops, and no billing consumer until billing exists in the database.
- No retry of a failed vehicle inside a pass. A refusal from `engine_apply` repeats on every pass, so the vehicle
  costs one `failed` per pass over the fleet until the cause is fixed; an alert on that series is asked of ops
  (`requests-to-ops.md`, 2026-10-26). The engine ends a batch at 100 closes, at the end of a time group, so a busy
  page is never refused for exceeding `engine_apply`'s bound; the rest is read on the next pass.
- Attempts before a park are counted in process memory. An event that kills the process (out of memory, a native
  crash) restarts the count every time and is never parked. Known limit: the crash loop shows as the systemd restart
  count, and as an `outbox.started` line for the consumer after each restart.
- No job that names unnamed places. A place counted during a geocoder outage gets its name from a later visit's
  lookup, which costs nothing extra and needs no procedure to list unnamed places.
- The geocoder's HTTP client is not closed at shutdown, like the SMS gateway's; the process exits right after.

## Consequences

- One process, one place to read timing (`rada/worker/jobs.py`), and one place for each rule (the services).
- Metrics an operator can alert on:
  - `rada_job_runs_total{job,result}`, `rada_job_seconds`, `rada_job_last_success_timestamp_seconds`;
  - `rada_worker_loop_failures_total{loop}`, `rada_worker_loop_alive{loop}` (loops and jobs);
  - `rada_worker_items_total{loop,outcome}`, the engine and sender counts;
  - `rada_worker_outbox_parked_total{consumer}` and `rada_outbox_parked_events{consumer}`;
  - `rada_payments_invariant_ok{name}`;
  - `rada_telemetry_partition_months_ahead{relation}` and `rada_telemetry_default_partition_rows{relation}`;
  - the outbox backlog gauges.
  Alert rules are ops' (requested).
- A long job (retention) holds a pool connection for its duration. The pool is sized for loops plus jobs (8).
- An event whose handler takes the process down (out of memory, a native crash), or that fails across restarts, is
  never parked: attempts and suspect failures are counted in memory and start again at each restart (section 7).
  The operator sees a restart loop instead: the systemd restart count, alert 3 (restart loop, `docs/ops/alerts.md`), and an
  `outbox.started` line for the consumer after each restart. Durable counting needs db (the claim returning the head
  event's failures, or an `events_fail` that records one) and waits for the first business consumer.

## Tests

`tests/worker/`:
- the scheduler: interval, jitter bounds, daily times, no overlap, timeout, isolation, early retry only on
  retryable, metrics and log lines, `repeat_while`;
- loops: `more`, backoff, heartbeat and readiness;
- shutdown: grace, then cancel, exit within the bound, rows released;
- composition: role, timeouts, a durable meter, no memory meter;
- the CLI.

Failure tests, in `tests/worker/test_failures_pg.py` (chaos-engineer; localhost and the per-run database only, one
fault at a time, through a relay in front of Postgres that can go silent or go down, or a provider that hangs or
loses its answer). Each was run, and each holds:
- **A dependency down** for more passes than `max_attempts`: nothing is parked, every failure is logged
  `db_unavailable` and transient, and the event is handled once the dependency is back.
- **The database going away mid-batch:** a batch handled but not acked is delivered again in full, so nothing is
  lost. Handlers must therefore be idempotent, as section 4 requires.
- **A silent network under a job:** the job fails within 4 s as transient, and the next run succeeds and stamps
  `last_success`.
- **A poison event:** it is parked after `max_attempts`, logged `outbox.poisoned` at error level and counted. Both
  `rada_worker_outbox_parked_total` and `rada_outbox_parked_events` show it. The stream goes on past it. Once
  released, the next retry pass handles it and ends its park.
- **A send past its deadline, or one whose answer was lost:** it ends `unknown` with `send_timeout` or
  `response_lost`. Later passes and the sweep never send it again.
- **A stop mid-batch:** the grace runs out and both parts are cancelled. The event in flight comes again, and the
  notice in flight is neither requeued nor sent by a second worker.
- **Two workers at once:** each notice is sent once. Two workers on one consumer handle each event at least once and
  at most once each. A claim holds no lease (it reads from the acked cursor), so a batch both workers claim before
  either acks is handled by both. That happens only while two processes overlap, as in a deploy, and it is safe
  only because handlers are idempotent.
One end-to-end scenario on the real database, through the composed worker (`tests/worker/test_scenario_pg.py`):
a fitted vehicle with a till and a published zone set drives from one terminus to the other about three hours before
the database's `now()`; the `engine` loop closes the trip `arrived`; one run of `alerts.job_trip_payment_alerts`
raises `no_payment` (an inbox row after the grace proves the callback path was alive); the `sender` loop sends the
owner one SMS naming the plate and the trip's end, through the fake gateway and the durable notice meter, and marks it
`sent`. Quiet hours are switched off on the run's own database for that test and restored after, so it never
depends on the hour it runs.
