# ADR-0031: Trip detection rules

## Status

Accepted, 2026-10-23. Covers `apps/api/rada/trips/` (engine version 1, state schema 1). Builds on ADR-0029, which
puts the algorithm in the worker and the state, trips and batch in the database.

## Context

A matatu's day is a chain of runs between stages. The engine has to turn a position stream into that chain in a
way an owner will accept, while GPS scatters around stages, trackers drop out, vehicles turn back between stages,
and the same positions must always give the same trips, because a replay after a fix has to land on the rows it
wrote before. The prototype on the droplet measured the noise thresholds on real data: moving from 5 km/h, a jump
filter at 180 km/h over 200 m, at least 4 satellites, stops from 20 s.

## Decision

1. **Pure and deterministic.** `run(state, positions, zones, config, cursor) -> Batch(state, cursor, trips,
   events)` reads no clock, no database and no randomness. Processing a day in batches of 1, 7, 50 or all
   positions gives the same final state and the same trips (asserted).
2. **Position quality first.** A position is consumed (the cursor advances) but ignored when it is quarantined,
   has no fix, has fewer than `min_sats` satellites, is not newer than the last accepted fix, or implies more
   than `jump_kmh` over more than `jump_min_m`. Three consecutive jump rejections mean the reference fix was the
   outlier, so it is dropped rather than poisoning the vehicle for ever.
3. **Zone membership is the SQL twin.** `rada.core.geo.distance_m` uses the earth radius of `fleet.zone_at`, the
   radius is inclusive and overlapping zones go to the nearest centre, a tie to the smaller zone and then the name
   (a stage drawn inside a town at the same centre is the stage), so the map and the engine agree on where a
   vehicle is. Zones are identified by name, so republishing a zone set does not look like leaving a stage.
4. **A trip needs an origin.** A vehicle is established at a zone after `dwell_s` (120 s) stationary inside it,
   counted across reporting gaps so a tracker that reports hourly overnight still has an origin in the morning.
   A trip starts at the first position outside that zone; `started_at` is its identity.
5. **A trip must be real before anyone sees it.** It stays a private candidate until it has travelled
   `min_trip_m` (1000 m) of path and got at least half that far from its origin, or passed another zone.
   A candidate that comes back and dwells is dropped silently, so stage-edge scatter and repositioning never
   produce a trip. Once confirmed, a trip is reported `live` every batch and always closes; it never disappears.
   If the engine loses its state mid-trip (9), it can no longer close that trip, so `trips.engine_apply` closes
   it as `stale` on the next batch, which no longer names it.
6. **How a trip closes**, each as `trips.trip_closed` with a `reason`:
   - `arrived`: dwells at a terminus (a `main` zone, or any zone when none is main), status `done`;
   - `short_turn`: dwells at a non-main zone, status `short`; that zone becomes the next origin;
   - `turned_back`: outside every zone, it has come back `turn_back_m` (2 km) from its far point; the trip closes
     `short` at the far point and a return leg starts there with `start_zone` null;
   - `long_stop`: stationary outside every zone for `long_stop_s` (45 min), or ignition off for `ignition_off_s`
     (10 min); closes `short` where it stopped;
   - `gap`: no accepted position for `max_gap_s` (30 min); closes `short` at the last known position.
   The database's `job_close_stale_trips` adds `stale` for a tracker that stops reporting altogether.
7. **One event type.** Every consumer that cares about a finished run (no-payment alerts, learned places from
   `turned_back`, reports) reads `trips.trip_closed` and its `reason`, so a new close rule is a new reason, not a
   new event.
8. **Summary, not path.** Distance is the haversine sum over moving segments only; `far_point`, `stops` (stationary
   episodes of `stop_min_s` or more inside the trip), `via` (start, zones passed, end, capped at 50) and
   `max_speed` are carried on the trip. Route keys are `<start>--<end>`, `<start>--live`, `<start>--<reason>` and
   `outside--<end>`. A slug never contains two hyphens in a row, so a key splits one way: with a single hyphen,
   "Kencom Stage" to "Ngara" and "Kencom" to "Stage Ngara" were one route. A name cut to 29 characters, or one
   that reads as an engine word (`live`, `gap`, `stale`, `long-stop`, `turned-back`, `outside`), carries a 4-hex
   hash of its full slug, so long stage names and a stage called "Gap" keep their own expected takings (review A15,
   amended 2026-10-23).
9. **State is versioned twice.** `ENGINE_VERSION` stamps trips and changes with any rule or threshold;
   `STATE_SCHEMA` changes only when the state's shape does. A state the engine cannot read (an unknown schema, or
   a malformed one) starts it fresh rather than misreading or failing every batch, and the batch says so
   (`Batch.reset`, `unknown_schema` or `state_invalid`) for the worker to log and count. The journey in flight is
   then closed as `stale` by the database (5). A fresh engine starts a trip only from a zone it has seen the vehicle
   dwell at, so a reset costs the trip in flight and every leg that carries it on outside every zone (turn-backs,
   gaps), until the vehicle next dwells at a zone; nothing after that changes and nothing is invented. Measured on
   the real log with zones inferred from its first half and replayed over the second (`tests/trips/test_replay.py`):
   up to 4 closes lost at one cut. With zones fitted to the whole log the loss looked like 1 or 2, which is why the
   test no longer fits zones to the data it scores. A `STATE_SCHEMA` bump costs every moving vehicle that much;
   ship a migration from the previous schema when it matters.

## Alternatives considered

- **Start a trip on ignition on.** Rejected: matatus idle with the engine running at stages, and ignition says
  nothing about which stage.
- **Close on arrival at the radius, without a dwell.** Rejected: it turns every stage on the way into a terminus.
- **Separate events per outcome** (`trips.short_turn`, `trips.long_stop`, `trips.turned_back_outside`).
  Rejected: every consumer would subscribe to all of them and the payloads would drift.
- **Odometer (IO 16) for distance.** Deferred: not every unit reports it, and the haversine sum is consistent
  across models; daily kilometres from the odometer are a separate report.

## Known limits, to be tuned in shadow mode

- A loop route that comes back past its origin trips the turn-back rule; such a tenant sets `turn_back_m=None`.
- More than two minutes stationary in traffic inside a pass-through zone reads as a dwell there.
- A vehicle that starts its day away from every zone is not counted until it first dwells at one.
- A position older than the last accepted fix is ignored, and the worker never reads one stored behind its
  cursor. That is harmless only while trackers send their backlog oldest first, which is argued, not guaranteed:
  6 of 18,249 real records were missed at a 10 s poll, with the same trips. The listener counts the records that
  break it (`rada_listener_records_out_of_order_total`, alert 33), and the tracker lockdown is asked to set the sorting
  (review A18).

## Fool pass

Redone 2026-10-23 after the review round found two false "checked" lines in the first pass. A rule is "tested"
only when a named test fails if the rule is broken. Each break below was made on a scratch copy of the engine and
run against `tests/trips/test_engine.py`; anything without such a test says "argued".

- "GPS scatter at a stage produces dozens of tiny trips." Changed: the candidate rule (5). Tested by
  `test_gps_noise_while_parked_at_the_stage_makes_no_trip` (30 minutes of 150 m scatter with speed spikes) and
  `test_leaving_the_stage_briefly_and_coming_back_is_not_a_trip`: lowering `min_trip_m` from 1000 to 50 fails both.
- "One bad first fix and every later position is a jump." Changed: the three-rejection reset (2). Tested by
  `test_a_bad_first_fix_is_abandoned_after_three_consistent_rejections`: never resetting fails it.
- "A tracker that reports hourly while parked never gets an origin." Changed: dwell counts across gaps (4). Tested
  by `test_parked_overnight_with_hourly_reports_then_the_first_trip_of_the_day`: forgetting the stage at a gap fails
  it.
- "Splitting the work differently gives different trips, so a replay rewrites history." Tested by
  `test_batches_of_any_size_produce_the_same_trips_and_state` (dropping the stop in progress from the state fails
  three of its sizes) and, on real noise, by `tests/trips/test_replay.py`.
- "A trip shown live disappears later." It could, and this pass wrongly said it could not: an engine that lost its
  state never closed the trip in flight, and the database then refused every later live batch of that vehicle
  (`live_trip_conflict`; review finding A1). Changed: the engine reports the reset (9) and `engine_apply` closes
  the abandoned trip as stale. Tested by `tests/trips/test_engine_pg.py` (a reset mid-trip ends in a stale close,
  then the next live trip is stored) and by the real-log cuts in `tests/trips/test_replay.py` (amended
  2026-10-23).
- "The engine and the map disagree about which stage a vehicle is in." They did, and this pass wrongly said
  they did not: `fleet.zone_at` broke a distance tie arbitrarily, so zones sharing a centre split. Measured by
  `tests/trips/test_zones_pg.py` (600 points agree for zones apart; zones sharing a centre agree since db
  added the same tie-break with `name collate "C"`, code-point order like Python's; amended 2026-10-23).
