# ADR-0029: The trip engine runs in the worker; the database owns the state, the trips and the batch

## Status

Accepted, 2026-10-17. Covers the `trips` module (migration 0016).

## Context

Turning a stream of positions into trips is the product's one piece of real algorithm: where a trip starts and
ends, what counts as a stop rather than traffic, which zone it passed through, how far it strayed. It will be
wrong at first and will change weekly for months, against recorded data, with judgement calls that are easier to
express and test in Python than in SQL.

The data layer still has to guarantee three things the worker cannot: that the engine's state survives a
restart, that a batch of positions is turned into trips exactly once even if the worker dies halfway, and that a
trip read back next month means what it meant when it was written.

## Decision

1. **The algorithm lives in the worker. The state lives here, opaque.** `trips.engine_states.state` is `jsonb`
   with its own `engine_version`. The database never reads inside it. A change to how a trip is detected is a
   worker deploy, not a migration, and `engine_version` on both the state and each trip says which code
   produced what.
2. **`trips.engine_apply` is one transaction per batch**, taking the state the worker ended with, the cursor it
   consumed to, the trips it touched and the events it wants on the outbox. A worker that dies mid-batch
   commits nothing, re-reads from the same cursor and recomputes the same trips. There is no partial batch and
   no reconciliation code anywhere.
3. **A trip is identified by `(vehicle_id, started_at)`.** The engine is deterministic over the same positions,
   so a recomputed batch produces the same start and the upsert updates rather than duplicates. This is what
   makes "replay the last hour after a bug fix" a safe operation instead of a data-cleaning exercise.
4. **The cursor never retreats** (`RD409 cursor_backwards`). A batch that re-reads older positions, which
   happens when a tracker delivers a buffered backlog, must not un-acknowledge what was already consumed.
5. **At most one live trip per vehicle**, as a partial unique index, and a batch that would open a second is
   refused rather than silently accepted. Trips in a batch are applied in `started_at` order, which is what
   lets one call close the open trip and open the next.
6. **A trip records the context that explains it**: the device that was linked when it started (resolved from
   the effective-dated link, not from the vehicle's current device), the published `zone_set_version` it was
   computed under, the `engine_version`, and the operating day it belongs to. Without those, a trip from last
   month cannot be defended to an owner who disputes it.
7. **Expected takings are a derived table, replaced wholesale** by a nightly job, per tenant, route and
   three-hour band of the operating day. A cell needs a minimum sample (default five trips) or it is not
   published at all, because a median of two is a rumour and a screen quoting it would be lying with a number.
8. **A trip abandoned by a dead tracker is closed as `short` with `stale_close`**, ending at the last position
   actually known rather than at `now()`. A vehicle permanently "on a trip" is worse than a short trip, and a
   flag means no report counts a guess as a measurement.
9. **`expected_cents` and `taken_cents` are on the trip from the start**, null until the payments module fills
   them, so the app's trip screen needs no second shape later.

## Alternatives considered

- **The engine in SQL, as a set of procedures over positions.** Rejected: the hard parts are heuristics with
  thresholds that will be tuned against recorded data, and a tuning run must not be a migration. SQL would also
  make the unit tests of the algorithm slower and less direct than the Python ones.
- **Trips written one call per trip.** Rejected: a batch usually closes one trip and opens another, and those
  two must be atomic or a vehicle briefly has none or two.
- **A surrogate trip id chosen by the worker.** Rejected: a worker that recomputes after a crash would have to
  remember the id it had not yet committed. `(vehicle, started_at)` is derived from the data itself, so the
  second attempt lands on the same row.
- **Storing the whole position list on the trip.** Rejected: positions are already in `telemetry.positions`,
  partitioned and retained; duplicating them would double the hot table. The trip keeps the summary (distance,
  duration, via, far point) and the reader can fetch the path when asked.
- **Expected takings as a materialised view.** Rejected for the MVP: the minimum-sample rule and the per-tenant
  delete are clearer as a job, and a managed cluster's refresh scheduling is one more thing to own.
- **Closing stale trips at `now()`.** Rejected: it would invent duration and distance nobody measured.

## Consequences

- `engine_apply` validates the payload it is given (array sizes, statuses, route-key shape, times), because the
  worker is the only caller but a bug there must not write a trip that cannot be read back.
- The worker needs `fleet.vehicle_for_imei` to map positions to a vehicle and `fleet.zone_set_for_engine` to
  read the geometry; both already exist and both take the time, so a replay resolves as of then.
- Payments will set `taken_cents` on completed trips, which is also what makes the expected-takings job produce
  anything; until then it correctly publishes nothing.
- `trips.job_close_stale_trips` must be scheduled hourly and `trips.job_refresh_expected_takings` nightly.
  Neither is correct if run only on demand.

## Fool pass

- "The worker crashes after writing trips but before saving the cursor, so the next run writes them again."
  Checked: state, cursor, trips and events are one transaction, and the trips would upsert onto the same rows
  anyway.
- "A tracker reconnects with a week of buffered positions and the engine rewinds the cursor." Changed: the
  cursor is refused if it retreats, and the backlog is processed as positions after the cursor rather than by
  moving it back.
- "A bug fix changes the algorithm and every trip in the database becomes unexplainable." Changed: both the
  state and each trip carry `engine_version`, and the trip carries the zone-set version too, so an old trip can
  be read with the rules that made it.
- "A device is swapped mid-day and yesterday's trips get the new IMEI." Checked: the trip's device comes from
  the effective-dated link as of the trip's start, which is the test that failed first and taught me the
  fixture was wrong rather than the rule.
- "Two workers process the same vehicle at once and both write a live trip." Checked: the engine state row is
  taken `for update` at the top of the batch, so the second worker waits, and the partial unique index would
  refuse a second live trip anyway.
- "Expected takings quote a confident number from two trips." Changed: a minimum sample, below which the cell is
  deleted rather than published, and the procedure returns `n` so the screen can say what it is based on.
- "A tracker dies mid-trip and the vehicle shows as on a trip for ever." Changed: the hourly job closes it as
  `short` with `stale_close`, ending at the last known position.
- "The refresh job cannot be run twice in one transaction." Changed, and found by the test: it was a temporary
  table with `on commit drop`, which fails on a second call; it is now one statement with data-modifying CTEs.

## Amendment 2026-10-23: recovery, repeats and late records (app review A1, A5, A8; db review DB-14)

The review ran three failure paths this ADR never exercised, and all three misbehaved.

- **An engine that starts from scratch was refused for ever.** A new state schema (or a lost state) drops the
  engine's open trip, the stored one stays `live`, and every later live batch was `live_trip_conflict` while the
  device kept reporting, so the stale job never helped. Decision: the batch is the engine's whole view of the
  open trip. A stored live trip the batch does not name is closed as stale before the batch is written, ended at
  `started_at + duration_s`. Rejected: a `p_reset` flag, because it depends on the engine knowing it was reset,
  which is exactly what failed; and refusing, which is the wedge.
- **A repeated batch announced its close twice.** Decision: a batch at exactly the stored cursor is a repeat and
  changes nothing, and `trips.trip_closed` is appended only for a trip the batch moved to closed, which also
  covers two workers' overlapping batches. Rejected: a compare-and-set cursor parameter, which changes the
  signature and still needs the second rule for overlapping batches.
- **A late backlog after a stale close left `stale_close = true` on an arrived trip.** Decision: an
  engine-closed trip is never reopened; a stale-closed trip may be resumed and closed by the engine, which clears
  `stale_close`, and its close follows the stale one as a correction for the same `trip_id`. Rejected: never
  resuming a stale-closed trip, which would throw away a measured paid run whenever a prepaid bundle runs out
  mid-trip for longer than the stale window, and with it the trip the fares should match.

Consequences: consumers of `trips.trip_closed` key on `trip_id` and let the last close win (the only consumer
today is the canary). While the backlog replays, a resumed trip shows as live again until the engine closes it,
so the payments of that window can still find it. Not covered by pgTAP: the stale job skipping a trip the engine holds locked (it needs
a second session).
