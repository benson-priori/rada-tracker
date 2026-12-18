# Reports spec (draft 2, 2026-10-26)

Draft 2 takes these reviews:
- worker's R1 (restart the odometer on a new link) and R2 (a gap clears the reading);
- security's SEC-10 (audit every export call).

Security's SEC-11 needs no change, because plates are unique platform-wide (0012).

**Owner:** db (`db-owner(a)`). **Reviewers:**
- worker: the `engine_apply` change and the cost;
- app: the consumer review, the `rada/reports` wrappers and the CSV writer;
- ops-and-security: section E of their checklist, isolation and the export.

**Built from:**
- the plan (the module table, line 150, and the API list: `GET /reports/today`, `/week`, `/export.csv`);
- the user's answers Q11 to Q13;
- in `requests-to-db.md`: app's gate inventory and odometer reading, worker's "compute on read" and its odometer
  design, and security's section E.

**Scope:** today and the last 7 days, the fleet to vehicle to trip drill-down, M-Pesa per km, a CSV export, and km
from the odometer. The routes stay deferred.

## 1. Decisions this rests on

| # | Rule |
|---|---|
| Q11 | Money columns need `payments_view`, within the member's vehicle scope |
| Q12 | An export covers at most 31 days |
| Q13 | "Today" is the operating day, 03:00 to 03:00 Nairobi, which is the UTC date (`core.operating_day`) |
| Gates | `reports` (Standard) for the reads; `reports_csv` for the export, a Premium candidate under Q7. If the user keeps CSV in Standard, it is a row in `billing.package_features`. Money columns also need the `payments` feature (billing spec, section 8) |
| Km | From IO 16, the odometer in metres. It is in every record of both live units; IO 199 never appears (app's reading) |

## 2. Compute on read, no snapshot

- **Figures are summed at read time.** The sources are `trips.trips` (count, `distance_m`, `expected_cents`,
  `taken_cents`, route), the payments placed on those trips, `payments.cash_handins`, and the new
  `trips.odometer_days`.
- **Why no nightly snapshot (worker's reasoning).** Closed days keep changing: a late match, a stale close, the
  engine reopening a trip, the expected-takings stamp. A snapshot would be stale exactly where owners look.
- **The cost:** about 20 trips per vehicle per day, so a 31-day fleet read at 200 vehicles is about 124,000 trip
  rows on `trips_by_day (tenant_id, operating_day, started_at desc)`.
  - The target is under 150 ms. It is measured with `EXPLAIN (ANALYZE, BUFFERS)` on a seeded local database at
    build time (database-optimizer), with the plan recorded in the landing notes.
  - The fallback only if it misses: `reports.job_refresh_days(p_limit)` over the last 2 or 3 closed days, on
    `every(900)`. Today would always be computed on read.
- **One money rule (DRY).** "Taken" per vehicle-day is computed by one internal function,
  `payments.vehicle_day_takings(p_tenant, p_from, p_to)`.
  - `payments.hesabu` is refactored onto it, with no signature change.
  - A pgTAP asserts that reports and hesabu agree for the same vehicle-day.

## 3. Odometer km (migration 0035, `engine_apply`; worker's design)

The engine reads positions in `(time, seq)` order past its cursor. A record arriving behind the cursor is never
applied, so no day needs recomputing.

- **The running reading per vehicle** is in db-owned columns on `trips.engine_states`: `odo_link` (the
  `fleet.vehicle_devices` row it was read under), `odo_at`, `odo_m`.
  - It is outside `p_state`, so the runner's state reset never loses it.
  - A different link restarts the chain with no increase (worker's R1). That covers a device swap, the next link,
    and a device moved A to B and back to A. Keyed on the imei, that last case would book all of B's km on A's
    return day, and the speed guard would not catch it over a gap of weeks.
- **`engine_apply` computes the km in SQL**, inside its own transaction, under the engine state's row lock. It reads
  the positions from the stored cursor to the new one, exactly as `engine_work_list` reads them: the link that
  covers the range, `time < until`, and non-quarantined rows only.
  - Successive applies cover disjoint ranges by construction. Overlapping batches from two workers therefore count
    each metre once.
  - km never comes from the worker.
  - `engine_apply` keeps its signature, so there is no stepped landing.
- **The rule, over consecutive readings:**
  - an increase counts, credited to the operating day of the later reading;
  - a decrease adds 0, counted in `decreases`;
  - an increase faster than 150 km/h (41.7 m/s) adds 0 and is counted in `anomalies`. The speed is judged over the
    gap or over 5 seconds, the trackers' usual reporting interval, whichever is longer, because the odometer is often
    credited a moment late and two readings sent almost together can carry several seconds of driving;
  - in every case the running reading moves to the new value;
  - a reading without IO 16 breaks the chain: the running reading is cleared, and the next reading with IO 16
    restarts it and adds 0 (R2). Bridging would book a long outage's km on one day, on top of the `gps` fallback
    for the days in between.
- **Table `trips.odometer_days`:**
  - columns: `tenant_id`, `vehicle_id`, `operating_day`, `km_m` (bigint), `anomalies`, `decreases`, `first_at`,
    `last_at`, `updated_at`;
  - primary key `(vehicle_id, operating_day)`;
  - forced tenant RLS;
  - upserted by `engine_apply` only;
  - kept as long as the trips are (about 365 rows per vehicle a year, small).
- **Fallback.** A vehicle-day with no odometer row, such as a unit without IO 16 or a day before this lands, takes
  the sum of its trips' `distance_m`, and the row says `km_source = 'gps'` instead of `'odometer'`.
- **Backfill.** Reports start at landing, and earlier days use the fallback until an operator runs
  `trips.odometer_refill(from, to, true)`, which counts past days again from the stored readings by the same rule.
  Without its last argument it only shows what would change.
- **Ops.** IO 16 must stay enabled in the commissioning and lockdown configuration (app's note).

## 4. Procedures

All are `rada_api`. Each begins with `tenancy.assert_member(p_actor, p_tenant, 'fleet_view')` and
`billing.require_feature(p_tenant, 'reports')`.
- Vehicle scope applies: a scoped member's fleet figures are the sums over the plates in its scope only, never
  the whole fleet (E1).
- The money columns (`expected_cents`, `taken_cents`, `cash_cents`, `cents_per_km`) are null unless the member
  holds `payments_view` and the tenant has `payments` (Q11, property gate).
- `p_from` and `p_to` are operating days, with `p_from <= p_to <= today` and at most 31 days in all. Otherwise RD400
  `range_invalid`.

| Procedure | Returns | Notes |
|---|---|---|
| `reports.fleet_days(p_actor, p_tenant, p_from date, p_to date)` | one row per operating day: `day`, `vehicles` (with any trip), `trips`, `km_m`, `km_source` (`odometer`, `gps` or `mixed`), `expected_cents`, `taken_cents`, `cash_cents`, `cents_per_km`, `trip_km_m` (the closed paid runs' own distance: km per trip is `trip_km_m / trips`, since `km_m` also counts the km driven between trips) | "Today" and "the 7 days" are this with `p_from = p_to = today`, and with `p_from = today - 6`. app's wrappers name them; there are no more procedures (DRY) |
| `reports.vehicle_days(p_actor, p_tenant, p_from, p_to, p_after_plate text default null, p_limit integer default 50)` | one row per vehicle and day, with the same columns but `trip_km_m`, plus `vehicle_id` and `plate` | Keyset by plate, at most 200 vehicles a page |
| trip drill-down | `trips.list_for_day(p_actor, p_tenant, p_day, p_vehicle)` | Exists; it gets the property gate from the billing spec, section 8 |
| `reports.export_rows(p_actor, p_tenant, p_from, p_to, p_after_started timestamptz default null, p_after_trip uuid default null, p_limit integer default 500)` | one row per trip: `day`, `plate`, `started_at`, `ended_at`, `start_zone`, `end_zone`, `distance_m`, `duration_s`, `expected_cents`, `taken_cents`, `payments` (count) | Needs `export` and `reports_csv`. Keyset `(started_at, id)`, at most 1,000 rows a page, 31 days. Every call is audited with the period and the cursor (E4, security's SEC-10: a made-up cursor must not skip the audit). That is at most about 125 rows for a full 31-day fleet export. No phone or payer column (E3) |

- **`cents_per_km`** is `round(taken_cents * 1000 / km_m)`, half up. It is null under 1 km. The rule is one SQL
  expression, with shared test vectors for app's rendering.
- **New hints:** `range_invalid` (RD400). `feature_off` and `permission_denied` already exist.
- **The CSV is written in Python, in one place** (app, `rada/reports/csv.py`). The SQL returns typed columns,
  never CSV text.
  - Every text cell starting with `=`, `+`, `-`, `@`, a tab or a carriage return gets a `'` prefix (E2).
  - Numbers stay numbers and are never prefixed.
  - The test vectors include each leading character and a plate, zone and reference made of them.
  - The daily export budget sits in the API layer and comes with the routes.

## 5. Tests (pgTAP, `tests/reports/*.sql`)

- **Isolation (E1).**
  - Another tenant's actor is refused on every procedure.
  - A scoped manager sees only their plates, in fleet totals too.
  - Without `payments_view`, the money columns are null and the rows are unchanged.
  - Without `reports`, RD403 `feature_off`.
  - Without `reports_csv` or `export`, the export is refused.
- **Bounds (E4):** 32 days, `p_to` after today, and `p_from > p_to` are refused; paging returns each trip once
  across pages.
- **Days (Q13):** a trip at 02:59 and one at 03:00 Nairobi fall on different days, computed with the
  `core.operating_day` cases, never `now()`-relative literals (the 03:00 trap in the db notes).
- **Odometer (worker's cases):**
  - 5202's 15 Oct shape, with drops to 0 and a revert, gives 0.63 km, not 0.39;
  - an increase across 00:00 UTC goes to the later day;
  - an overlapping apply `(c0, c2]` after `(c0, c1]` adds only `(c1, c2]`;
  - a repeat at the stored cursor changes nothing;
  - a device swap adds no increase, nor does a device moved A to B and back to A;
  - a reading without IO 16 clears the chain, and the next one adds 0;
  - a jump above 150 km/h adds 0 and counts one anomaly;
  - readings sent at the same moment keep the driving between them, up to 5 seconds at 150 km/h;
  - a day without IO 16 reports `gps`.
- **Money:** reports equal hesabu for the same vehicle-day; `cents_per_km` vectors.
- The grants, conventions and RLS suites take the new procedures and the table.

## 6. Work split and order

1. **db.** Migration 0035, after billing's 0034 (`billing.require_feature` must exist):
   - `trips.odometer_days`, the engine-state columns and the `engine_apply` change;
   - `payments.vehicle_day_takings` and hesabu onto it;
   - the three report procedures;
   - pgTAP, CONTRACT.md and errors.md, the grants;
   - an amendment to ADR-0031 (km from IO 16).
2. **worker:** re-run the engine loop's tests; extend `tests/worker/test_scenario_pg.py` to assert a day's km.
3. **app:** the `rada/reports` wrappers and the CSV writer with its vectors; the routes later.
4. **ops-and-security:** the review of section E; that IO 16 stays in the lockdown parameters.

## 7. Gate notes

- **engineering-standards.**
  - Scalability: every read is bounded by 31 days, keyset-paged and aggregated in SQL, with the plan measured
    before landing.
  - Integrity: km is computed under the row lock from the stored cursor.
  - DRY: one takings function, one `cents_per_km` rule, one CSV writer.
  - Security: the member, scope, permission and feature are checked in every procedure.
- **sql-pro and database-optimizer** load at build time, for the aggregates and the plans.
- **Gaps left on purpose:**
  - no snapshot table, unless the measurement says otherwise;
  - no odometer backfill;
  - the daily export budget waits for the routes.
