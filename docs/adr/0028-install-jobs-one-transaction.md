# ADR-0028: The install job is a state machine with one irreversible step

## Status

Accepted, 2026-10-17. Covers the `install` module (migration 0015).

## Context

An install happens in the field: a technician on a phone, often on one bar of signal, fitting a tracker under a
dashboard. The data layer has to survive that environment, not an office one. Three things follow from it.

A request may be sent twice because the first response never arrived. A check may be recorded twice for the same
reason. A photo may be uploaded twice. None of those may produce a second row, because a duplicate check or a
second open job is worse than a lost one: it makes the screen lie about what has been done.

And one step is not like the others. Going live means the device is linked to the vehicle, the device is
commissioned, the request is closed, billing starts and the owner is told their vehicle is live. If any part of
that lands without the others, nobody can recover it from the field: a vehicle live in the app with no device
link shows no position and no trips, and a device linked with no subscription is a vehicle Rada tracks for free
and cannot explain.

## Decision

1. **A job is a state machine**: `scheduled` to `checks_running` to `live`, or out to `returned` or
   `cancelled`. The vocabulary is a check constraint; the transitions are enforced in the procedures, each of
   which names the current status in its error (`RD409 job_state`) so the technician's screen can say what
   happened rather than "error".
2. **Every step is idempotent, by key rather than by convention.** One open request per plate, one open job per
   request, one check per `(job, kind)`, one photo per `(job, kind)` and one per `(job, digest)`, all as partial
   or plain unique indexes. Re-scanning the same tracker, re-recording a check, re-uploading a photo and calling
   `job_activate` on a job that is already `live` all return the current state and write nothing new.
3. **`install.job_activate` is one transaction and refuses rather than half-finishes.** In order: the job must
   be `checks_running` with a scanned device; `power`, `ignition`, `gps` and `sim` must each have a `pass`, and
   the error names the missing ones; a `before` and an `after` photo must exist; the vehicle must exist. Only
   then, in the same transaction: the device link, the commissioning, the job, the request, and the two events
   for billing and the owner notice.
4. **The device link goes through `fleet.link_device`**, the internal half of the procedure a tenant uses. The
   technician path and the owner path cannot diverge on the one-open-link rules, the device checks or the
   effective dating. Extracting that was the point at which install stopped being able to invent its own rules.
5. **`job_scan` has a distinct code for every way it goes wrong**: `device_unknown`, `device_retired`,
   `device_faulty`, `device_wrong_fleet`, `device_installed`, `device_on_other_job`, plus `imei_invalid`. A
   technician holding a unit that will not scan needs to know whether to fetch another one, call the office or
   check the plate, and a single `RD409 conflict` cannot tell them. Amended 2026-11-02: a unit another tenant
   holds now reads `device_unknown`, with the same message, before any check of its state, so a scan cannot probe
   another fleet's inventory; `device_wrong_fleet` is no longer raised.
6. **Changing the scanned device clears the recorded checks.** Power, ignition, GPS and SIM were measured on the
   unit now back in the bag. Photos are kept, because they are of the vehicle.
7. **A technician is never a member of the tenant.** No procedure here takes a tenant from the caller: it comes
   from the job. `install.visible_job` resolves the job once, checks that the caller is its technician (or staff
   with the right permission), and sets bypass rather than a tenant context, so every procedure filters by the
   job id it was given. The answer for someone else's job is `job_not_found`, identical to an id that does not
   exist.
8. **Photo metadata only.** The database stores the object key, the digest, the size and the content type. The
   image is in object storage, and the digest is what makes a retried upload a no-op.
9. **`job_return` is a first-class ending**, with a reason, keeping the checks and photos that explain the
   visit, releasing the tracker and reopening the request. A visit that could not be completed is a normal
   outcome and the schema says so.

## Alternatives considered

- **One `job_complete` procedure that takes everything (checks, photos, device) in one call.** Rejected: on one
  bar of signal, a single large call is the one most likely to be cut off, and it cannot report which check
  failed. Small steps with a final transaction fail in places the technician can act on.
- **Letting `job_activate` create the vehicle when the plate has none.** Rejected: it would create a vehicle no
  owner had chosen, with no model or seats, from a plate typed in the field. `RD404 vehicle_not_found` names the
  plate so the office can create it in seconds while the technician waits.
- **A single `conflict` code for `job_scan`.** Rejected, see decision 5.
- **Enforcing the required checks in the application.** Rejected: the database is where the irreversible step
  happens, so it is where the preconditions belong. The app may check first for a faster answer.
- **Letting `job_activate` call `devices.mark_commissioned`.** Rejected: that procedure asserts a staff
  permission, and the actor here is a technician. The commissioning is a one-field update on a device the
  procedure has already verified through the link, so it happens inline, under bypass, with the audit row.
- **Uninstall as `job_return` on a live job.** Rejected: removing a fitted tracker is a different workflow with
  its own evidence, and folding it in would let a mistyped call unlink a working vehicle.

## Consequences

- `install.job_activate` is the only procedure in the system that writes to four schemas at once
  (`install`, `fleet`, `devices`, `core`). That is deliberate and it is why it is one transaction, but it also
  means its tests are the ones to keep honest: the pgTAP file asserts each refusal and then the full success.
- Billing learns about a new subscription from `install.job_activated` on the outbox, not from a call. When the
  billing module lands it must be idempotent on the job id, because the outbox is at-least-once.
- A technician without a registered mobile device cannot be scheduled, which couples `install` to
  `identity.devices`. That is the right coupling: the job app signs in with that device.
- The request's plate, not its vehicle id, is the identity of the thing being installed on, because the vehicle
  may be created between the request and the activation. `job_activate` re-resolves the vehicle by plate.

## Fool pass

- "The technician taps Activate, the response is lost, they tap again, and the device is linked twice or billing
  is told twice." Changed: `job_activate` on a `live` job returns the job unchanged, and the link itself is
  idempotent in `fleet.link_device`. The outbox is at-least-once by design, so billing must dedupe on the job
  id, which is now written down for that module.
- "Two technicians scan the same tracker at the same time." Checked: `jobs_one_open_per_imei` is a partial
  unique index over running jobs, and `job_scan` reports `device_on_other_job` rather than a unique violation.
- "A technician scans a tracker that is already on a car." Checked: `device_installed`, from the open link in
  `fleet.vehicle_devices`, not from the device row, because the link is the fact that matters.
- "The first unit is dead, they scan a second, and the passing checks from the first unit carry over."
  Changed: changing the scanned device clears the checks (decision 6). This is the finding that most needed the
  pass.
- "A contractor is sent to a fleet they are not cleared for." Checked: `fleets_allowed` is asserted in
  `job_create` with `RD403 fleet_not_allowed`.
- "Staff cancel the request while the technician is under the dashboard." Changed: `request_cancel` refuses with
  `RD409 job_in_progress` once the job is `checks_running`.
- "The job goes live but the owner is never told, because the notification failed." Accepted and bounded: the
  owner notice is an outbox event in the same transaction, so it cannot be lost, only delayed; delivery is the
  alerts module's problem and has its own retry.
- "A technician reads another technician's job by guessing an id, and learns a customer's plate." Checked:
  `visible_job` answers `job_not_found` for a job that is not theirs, identical to an unknown id.
- "`job_activate` leaves the device commissioned but the job not live, because the last update fails."
  Checked: it is one transaction; there is no commit between the parts, so a failure anywhere rolls back all of
  it, including the events.
