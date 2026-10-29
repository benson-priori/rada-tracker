# ADR-0027: A vehicle's payment target and device link are effective-dated rows

## Status

Accepted, 2026-10-17. Covers the `fleet` module (migration 0012).

## Context

Two facts about a vehicle change over its life and both are read retroactively:

- **Which till or paybill its money goes to.** A payment arrives minutes to days after the trip it pays for,
  and Safaricom retries confirmations. Matching asks "which vehicle did this shortcode belong to when the
  payment was made", not "now".
- **Which tracker is on it.** A device is swapped when it fails, moved between vehicles in a SACCO, and a
  tracker that was offline for a week delivers a buffered backlog on reconnect. Attributing a trip asks "which
  vehicle carried this IMEI at the time of these positions".

Both could be a column on `fleet.vehicles`, updated in place. The trip engine and the payment matcher would then
be correct only for the present, and every historical answer would silently change the moment someone swapped a
device or edited a till.

## Decision

1. **Both are rows with a validity window**, `fleet.vehicle_payment_targets` and `fleet.vehicle_devices`, each
   with `effective_from` and a nullable `effective_to`. The open row is the one in force. A change closes the
   open row at the instant the new one opens, so the windows are contiguous and never overlap; a partial unique
   index on `(vehicle_id) where effective_to is null` is the arbiter, with a second one on `(imei)` so a device
   is on at most one vehicle at a time.
2. **A window of zero length is deleted, not kept.** If the superseded row's `effective_from` is at or after the
   new row's, it never had any duration, so no payment or position could have resolved to it and it is removed
   rather than closed. The audit row for each change is written regardless, so the trail of who changed what is
   complete even when the effective-dated table has nothing to show.
3. **Reads are explicitly as-of.** `fleet.vehicle_for_imei(p_imei, p_at)` and
   `fleet.vehicle_by_payment_target(p_shortcode, p_account_ref, p_at)` both default `p_at` to `now()` but take
   it, and the worker passes the record's own timestamp. `fleet.vehicle_t` flattens only the row currently in
   force, for screens.
4. **No foreign key from `fleet.vehicle_devices` to `devices.devices`.** The device is verified inside
   `fleet.vehicle_link_device` (in inventory, owned by this tenant, not retired). The reason is not RLS, which
   ADR-0025 settled: it is that devices are inventory owned by Rada staff and a vehicle link is a tenant fact,
   so the tenant table must not constrain against rows its policy cannot see.
5. **Zone sets are versioned, not edited.** A tenant has at most one `draft` and any number of `published` sets,
   each with a tenant-local `version`. Publishing takes the next version and keeps the previous set; a trip
   records the version it was computed under, so a route that was "within the stage" last month stays
   explainable after the stage moves. A new draft copies the published zones, because editing geometry from
   scratch is how a tenant loses a stage by accident. Exactly one zone is the main stage, enforced at publish
   and by a partial unique index.
6. **A payment target is unique among the targets in force.** Two vehicles cannot share a till, or a paybill
   plus account reference, while both are open (`RD409 target_in_use`), because a payment to a shared target
   could not be attributed. Historical rows may of course repeat a shortcode.

## Alternatives considered

- **Columns on `fleet.vehicles` plus an audit trail.** Rejected: an audit row is prose for humans, not a
  queryable as-of fact. The matcher would have to parse audit history to answer a question it asks thousands of
  times a day.
- **A full temporal table with system-versioned history (triggers writing a shadow table).** Rejected for the
  MVP: it answers "what did the row look like then" for every column, which nobody asks, at the cost of a
  trigger on the hot path. Two narrow effective-dated tables answer the two questions actually asked.
- **`tstzrange` with an exclusion constraint instead of two columns.** Tempting and more rigorous about
  overlaps, but it needs `btree_gist` on a managed cluster and makes the common query ("the open row") read less
  obviously than `effective_to is null`. Revisit if a third effective-dated fact appears.
- **Letting a till be shared between vehicles of one SACCO.** Rejected: it is precisely the case where a
  payment cannot be attributed to a vehicle, and the product's whole claim is per-vehicle takings. A SACCO that
  wants one till gets one paybill with a per-vehicle account reference, which is what `account_ref` is for.

## Consequences

- Every write path that changes either fact must close the open row in the same transaction, which is why both
  changes live in one procedure each rather than in the caller.
- `fleet.latest_positions` reaches the position through the open device link, so a device moved yesterday does
  not drag yesterday's position onto today's vehicle, and a vehicle whose device was removed shows no position
  rather than a stale one.
- Retiring or selling a vehicle closes both windows, so telemetry and payments stop resolving to it while its
  history stays intact.
- The install module will link a device through `fleet.vehicle_link_device` inside `job_activate`, so the link
  is created by the same code path whether a technician or an owner does it.

## Fool pass

- "The owner changes the till twice while fixing a typo, and your history shows a target that was never real."
  Changed: a zero-length window is deleted rather than closed (decision 2), and the pgTAP case asserts it. The
  audit rows still record both edits.
- "A buffered tracker delivers a week of positions after being moved to another vehicle, and you attribute the
  whole backlog to the new one." Checked: `vehicle_for_imei` takes the record's timestamp, and the test asserts
  that a time before the link existed resolves to no vehicle at all.
- "Two SACCO vehicles share a till and your matcher silently picks one." Changed: a target in force is unique
  among open targets, with `RD409 target_in_use`, and the test asserts it.
- "A member with a vehicle scope can read any vehicle by guessing a uuid." Checked: `fleet.visible_vehicle`
  reads through the tenant policy and answers `RD404 vehicle_not_found` for another tenant's vehicle and for a
  plate outside the scope, so the two are indistinguishable.
- "Publishing a zone set with no main stage produces a tenant whose trips never start." Changed: publish refuses
  with `RD409 main_zone_required` rather than accepting a set the engine cannot use.
- "Someone edits the published geometry and last month's trips stop making sense." Changed: published sets are
  immutable, editing happens in a draft, and publishing takes a new version that trips record.
- "The cooling period is checked in the API, so a direct procedure call changes the till during a SIM-swap
  window." Changed: `fleet.vehicle_set_payment_target` reads `identity.users.cooling_until` itself and raises
  `RD403 cooling_period`. The API check stays, as a faster answer, not as the control.
- "Your live map calls a device online because it reported recently." Changed: `online` is the listener's view
  of the TCP session, read from the device row, while `stale` is a ten-minute threshold on the position time.
  They answer different questions and the map shows both.
