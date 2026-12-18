# Rada database contract

Every procedure a process role may call, grouped by role. The app session codes its wrappers
against this file and `db/errors.md`; nothing else in `db/` is an interface. Breaking changes ship
under a new name (`fn_v2`), never by editing a published signature. Status per module is in the
changelog at the end.

## Conventions

- Call shape: `select * from schema.fn($1, ...)` for row or set results, `select schema.fn($1, ...)`
  for scalars. The Python helper `Db.call` / `call_one` / `call_value` in `rada/core/db.py` does this.
- `p_actor uuid` is the authenticated principal (`identity.users.id`). The database cannot
  authenticate; it trusts the actor id the API passes after its own session check, then enforces
  membership and permission itself. Never pass an actor the API did not authenticate.
- `p_tenant uuid` names the tenant the actor acts in. Procedures verify membership inside
  (`tenancy.assert_member`) and never trust it. `p_tenant = null` means "acting as Rada staff";
  the procedure then verifies `identity.assert_staff(p_actor, <perm>)`.
- Object ids that the actor may not see raise `RD404`, not `RD403`, so ids cannot be probed.
- Errors: custom SQLSTATEs `RD400 RD401 RD403 RD404 RD409 RD429`; the `hint` is the stable machine
  code. The full catalogue is `db/errors.md`. Any other SQLSTATE is a bug or a misuse.
- Times are `timestamptz` (UTC on the wire). Money is integer cents. Operating day = `core.operating_day`.
- Listener and worker procedures are machine paths: they take no actor and write no `audit.record`
  per call; their inputs are themselves the append-only record (`telemetry.raw_packets`,
  `core.events`). Every actor-driven mutation writes an audit row in the same transaction.
- Retries: every procedure is safe to call again with the same arguments after a connection loss.
  Where a retry would otherwise double-apply, the procedure says how it dedupes.

## Composite types (`db/types/`)

| Type | Attributes |
|---|---|
| `identity.actor_t` | `user_id uuid, kind text, staff_role text, memberships jsonb, stepped_up boolean, session_id uuid, stepped_up_until timestamptz, cooling_until timestamptz, device_id uuid, session_kind text, roles text[]` (returned by `identity.session_get_actor`; `staff_role` carries the technician role for technicians; `memberships` is `[{"tenant_id", "role", "vehicle_scope"}]`) |
| `identity.session_t` | `session_id uuid, kind text, device_id uuid, device_name text, created_at timestamptz, last_seen timestamptz, trusted_until timestamptz, user_agent text` |
| `identity.user_t` | `id uuid, kind text, phone text, email text, name text, role text, status text, cooling_until timestamptz, has_password boolean, has_totp boolean, created_at timestamptz, roles text[]` |
| `identity.device_t` | `device_id uuid, user_id uuid, name text, platform text, status text, created_at timestamptz, approved_at timestamptz` |
| `tenancy.tenant_t` | `id uuid, kind text, name text, status text, owner_user_id uuid, created_at timestamptz, owner_name text, owner_phone text` (`owner_user_id`, `owner_name` and `owner_phone` are null when the tenant has no active owner membership; the phone is unmasked, the API decides who sees it) |
| `tenancy.member_t` | `tenant_id uuid, user_id uuid, role text, vehicle_scope text[], name text, phone text, since timestamptz` |
| `tenancy.invite_t` | `id uuid, tenant_id uuid, phone text, role text, vehicle_scope text[], invited_by uuid, expires_at timestamptz, created_at timestamptz` |
| `tenancy.transfer_t` | `id uuid, tenant_id uuid, from_user uuid, to_user uuid, status text, started_at timestamptz, accepted_at timestamptz, confirmed_by uuid, confirmed_at timestamptz, completed_at timestamptz, expires_at timestamptz, expired boolean, fleet_name text, from_name text, from_phone text, to_name text, to_phone text` (the phones are returned in full; the API shows a phone only to the audience allowed to see it) |
| `tenancy.membership_t` | `tenant_id uuid, role text, vehicle_scope text[]` (`vehicle_scope null` = all vehicles) |
| `devices.device_t` | `imei text, model text, sim_iccid text, firmware text, profile text, status text, tenant_id uuid, plate text, first_seen timestamptz, last_seen timestamptz, peer text, online boolean, quarantined boolean, attested_iccid text, attested_at timestamptz, commissioned_at timestamptz, created_at timestamptz` |
| `devices.command_t` | `id bigint, imei text, tenant_id uuid, command text, status text, source text, actor uuid, created_at timestamptz, sent_at timestamptz, answered_at timestamptz, response text` |
| `devices.rejected_t` | `imei text, attempts integer, first_seen timestamptz, last_seen timestamptz, peer text` |
| `devices.profile_t` | `model text, name text, params jsonb, updated_at timestamptz` |
| `telemetry.position_t` | `seq bigint, imei text, time timestamptz, received_at timestamptz, lat double precision, lon double precision, alt integer, angle integer, sats integer, speed integer, priority integer, event_io integer, io jsonb, quarantined boolean` |
| `telemetry.latest_t` | `imei text, plate text, tenant_id uuid, time timestamptz, received_at timestamptz, lat double precision, lon double precision, alt integer, angle integer, sats integer, speed integer, ignition integer, io jsonb, online boolean, quarantined boolean` |
| `fleet.vehicle_t` | `id uuid, tenant_id uuid, plate text, model text, seats integer, status text, current_imei text, device_since timestamptz, payment_target_kind text, payment_target_ref text, created_at timestamptz` |
| `fleet.payment_target_t` | `id uuid, vehicle_id uuid, kind text, till text, paybill text, account_ref text, effective_from timestamptz, effective_to timestamptz, set_by uuid, created_at timestamptz` |
| `fleet.vehicle_device_t` | `id uuid, vehicle_id uuid, imei text, effective_from timestamptz, effective_to timestamptz, linked_by uuid, created_at timestamptz` |
| `fleet.zone_set_t` | `id uuid, tenant_id uuid, version integer, status text, zones integer, published_at timestamptz, created_at timestamptz` |
| `fleet.zone_t` | `id uuid, zone_set_id uuid, name text, lat double precision, lon double precision, radius_m integer, main boolean, aliases text[]` |
| `fleet.learned_place_t` | `id uuid, tenant_id uuid, kind text, name text, name_source text, lat double precision, lon double precision, visits integer, visits_7d integer, first_seen timestamptz, last_seen timestamptz, status text, zone_id uuid, inside_zone text` |
| `fleet.named_stage_t` | `id uuid, name text, aliases text[], lat double precision, lon double precision, radius_m integer, source text, catalogue text, stop_id text, status text, version integer, created_at timestamptz, updated_at timestamptz, updated_by_name text` |
| `fleet.stage_suggestion_t` | `id uuid, tenant_id uuid, tenant_name text, zone_id uuid, zone_name text, lat double precision, lon double precision, name text, note text, status text, suggested_at timestamptz, suggested_by_name text, decided_at timestamptz, decision_note text, stage_id uuid, stage_name text` |
| `fleet.vehicle_position_t` | `vehicle_id uuid, plate text, imei text, time timestamptz, received_at timestamptz, lat double precision, lon double precision, angle integer, speed integer, ignition integer, online boolean, stale boolean` |
| `install.request_t` | `id uuid, tenant_id uuid, vehicle_id uuid, plate text, contact_phone text, notes text, status text, job_id uuid, created_by uuid, created_at timestamptz` |
| `install.technician_t` | `user_id uuid, name text, phone text, role text, employer text, fleets_allowed uuid[], has_device boolean, active boolean, created_at timestamptz` |
| `install.job_t` | `id uuid, tenant_id uuid, request_id uuid, vehicle_id uuid, plate text, technician_id uuid, status text, imei text, scheduled_for timestamptz, started_at timestamptz, activated_at timestamptz, returned_at timestamptz, return_reason text, created_at timestamptz` |
| `install.job_check_t` | `id uuid, job_id uuid, kind text, result text, value jsonb, at timestamptz, by_user uuid` |
| `install.job_photo_t` | `id uuid, job_id uuid, kind text, storage_key text, sha256 text, bytes integer, content_type text, at timestamptz` |
| `trips.trip_t` | `id uuid, tenant_id uuid, vehicle_id uuid, plate text, imei text, status text, started_at timestamptz, ended_at timestamptz, start_zone text, end_zone text, via jsonb, far_point jsonb, distance_m integer, duration_s integer, max_speed integer, stops integer, route_key text, zone_set_version integer, engine_version integer, stale_close boolean, expected_cents integer, taken_cents integer, close_reason text, reasons text[], threshold_version integer, departure_odometer_m bigint, arrival_odometer_m bigint, km_source text, checkpoints_passed smallint, checkpoints_total smallint` |
| `payments.payment_t` | `id uuid, tenant_id uuid, trans_id text, source text, amount_cents integer, trans_time timestamptz, operating_day date, shortcode text, account_ref text, payer_masked text, vehicle_id uuid, plate text, trip_id uuid, state text, reason text, created_at timestamptz` |
| `payments.cash_handin_t` | `id uuid, tenant_id uuid, vehicle_id uuid, plate text, operating_day date, amount_cents integer, note text, by_user uuid, updated_at timestamptz, version integer` |
| `reports.fleet_day_t` | `day date, vehicles integer, trips integer, km_m bigint, km_source text, expected_cents bigint, taken_cents bigint, cash_cents bigint, cents_per_km bigint, trip_km_m bigint` (money attributes null when the reader may not see money; `km_source` is `odometer`, `gps` or `mixed`, null on a day with no distance; `trip_km_m` is the closed paid runs' own distance, the figure to divide by `trips`) |
| `reports.vehicle_day_t` | `vehicle_id uuid, plate text, day date, trips integer, km_m bigint, km_source text, expected_cents bigint, taken_cents bigint, cash_cents bigint, cents_per_km bigint` (as `fleet_day_t`; `km_source` is `odometer` or `gps`) |
| `reports.export_row_t` | `trip_id uuid, day date, plate text, started_at timestamptz, ended_at timestamptz, start_zone text, end_zone text, distance_m integer, duration_s integer, expected_cents integer, taken_cents integer, payments integer` (money attributes null when the reader may not see money) |

Types are append-only: attributes may be added at the end, never renamed or retyped.

## Role `rada_listener`

### `devices.boot_reset() returns void`
Run once at process start. Every device becomes `online = false` with `peer = null`; every command in
state `sent` becomes `timeout`. Writes one audit row `devices.boot_reset` (actor null) with the counts.
Idempotent.
```sql
select devices.boot_reset();
```

### `devices.session_started(p_imei text, p_peer text) returns boolean`
`true` when the IMEI is in inventory and not `retired`: the device is marked `online`, `peer` and
`last_seen` are set, `first_seen` is set once, and status `assigned`/`offline` becomes `online`
(`stock` and `tamper` keep their status, only the `online` flag changes). An `offline → online`
transition appends event `device.online`; a device already online from a different peer appends
`device.duplicate_session` (the session is still accepted; the listener closes the older socket).
`false` otherwise: the attempt is counted in `devices.rejected_connections` (any digit string of 1
to 20 chars is counted; other input is counted under the imei `!malformed`). Never raises for
tracker input.
```sql
select devices.session_started('354002395635202', '41.90.1.2:51234');
```

### `devices.session_ended(p_imei text, p_peer text) returns void`
Marks the device offline only if its stored `peer` still equals `p_peer`, so a newer session from
another peer is not clobbered. Status `online` becomes `offline`; appends `device.offline`. Any
command for that IMEI in state `sent` becomes `timeout` (same rule as the old listener on
disconnect). No-op if the peer differs or the device is unknown.

### `devices.note_rejected(p_imei text, p_peer text) returns void`
Counts a refused connection. `session_started` already calls it; the listener needs it only for
refusals that happen before `session_started` (for example a malformed handshake).

### `devices.next_queued_command(p_imei text) returns table(id bigint, command text)`
Zero rows when nothing is queued **or** another command for the IMEI is in state `sent` (one in
flight per IMEI is enforced in the database). Otherwise the oldest `queued` command.

### `devices.mark_command_sent(p_id bigint) returns boolean`
`queued → sent`, sets `sent_at`. Returns `true` on transition, `false` when the command is in any
other state or does not exist. Raises `RD409 command_in_flight` if another command for the same
IMEI is already `sent`.

### `devices.mark_command_answered(p_id bigint, p_response text) returns boolean`
`sent → answered`, stores the response and `answered_at`. `false` if not `sent`. Raises
`RD400 response_too_long` above 65536 characters.

### `devices.mark_command_timeout(p_id bigint) returns boolean`
`sent → timeout`. `false` if not `sent`.

### `devices.expire_queued(p_older_than timestamptz) returns integer`
`queued → expired` for commands created before `p_older_than`; returns the count. Cheap (partial
index on queued commands); safe to call every second.

### `devices.attest_sim(p_imei text, p_iccid text) returns boolean`
Compares the ICCID the tracker reported (the listener asks `getimeiccid` once per session) with inventory. If
inventory has no ICCID yet, binds it and returns `true`. On match returns `true`. On mismatch records
`attested_iccid/attested_at`, writes audit `devices.attestation_failed` and event `device.attestation_failed`, and
returns `false`. It never sets `quarantined` (flag only, the user's decision 2026-11-08); staff accept the reported
SIM with `devices.clear_quarantine(p_accept_iccid)`.
Errors in order: `iccid_invalid` (not 18 to 22 digits), `device_unknown`.

### `telemetry.ingest_batch(p_imei text, p_peer text, p_raw bytea, p_records jsonb) returns table(inserted integer, duplicates integer, rejected integer, quarantined boolean)`
One transaction per AVL packet. `p_raw` is the AVL body (codec byte through the trailing record
count; no preamble, length or CRC; at most 70000 bytes). `p_records` is a JSON array of records as
`parse_avl` produces them:
```json
{"time": "2026-10-16T08:04:46+00:00", "priority": 1, "lon": 36.8, "lat": -1.3, "alt": 1660,
 "angle": 90, "sats": 9, "speed": 42, "event_io": 239,
 "io": {"239": 1, "240": 1, "66": 12450, "16": 1234567, "21": 4}}
```
Rules, in order:
1. The device must be in inventory (`RD404 device_unknown`) and not retired (`RD409 device_retired`).
   `p_records` must be an array of at most 1000 objects (`RD400 records_invalid`,
   `RD400 batch_too_large`); an empty array stores the raw packet and returns zeros.
2. The raw packet is appended to `telemetry.raw_packets` (append-only, partitioned by month).
3. A record is **rejected** (counted, not stored, never an error) when its `time` is more than
   5 minutes after `now()` or more than 60 days before it, or `lat`/`lon` are out of range.
4. Remaining records are inserted into `telemetry.positions` with
   `on conflict (imei, time, lat, lon, io_hash) do nothing`; the conflicting ones are **duplicates**.
   `io_hash` is `md5(io::text)`. A retried packet therefore inserts nothing and counts duplicates.
5. Ignition edges are derived exactly as the old `store.save_records`: over the rows actually
   inserted, in time order, starting from `telemetry.latest.ignition`, every change of `io."239"`
   writes `telemetry.device_events(kind = 'ignition', value)`; dedupe on `(imei, time, kind)`.
6. If the oldest inserted record is older than `latest.time`, one `device_events` row
   `kind = 'clock_backwards'` is written with `value` = seconds of the jump (a flag, not a rejection).
7. `telemetry.latest` is upserted from the newest accepted record when `time >= latest.time`;
   `devices.last_seen` is bumped.
8. If the device is quarantined, positions are stored with `quarantined = true`, no event is
   appended, and the result says `quarantined = true`. Otherwise, when `inserted > 0`, one event
   `telemetry.received {imei, tenant_id, from_time, to_time, count}` is appended for the worker.
9. If the device is not quarantined and its oldest inserted record is at or before `latest.time` (as it stood before
   the batch) and at or before
   the engine cursor of the vehicle linked at that record's time, that vehicle's operating day goes on
   `trips.rerun_queue` (the re-run, 0051), keeping the earliest late time and bumping the row's revision. A
   back-fill's day-bounded row (0057) becomes unbounded, so its window runs to now again. A batch wholly after
   `latest.time` skips this.
Any raise means the listener sends no ACK; the tracker resends and the retry is clean by rule 4.
Errors in order: `imei_invalid`, `device_unknown`, `device_retired`, `packet_too_large`,
`records_invalid`, `batch_too_large`.
```sql
select * from telemetry.ingest_batch('354002395635202', '41.90.1.2:51234', decode('0801', 'hex'),
  '[{"time":"2026-10-16T08:04:46+00:00","priority":1,"lon":36.8,"lat":-1.3,"alt":1660,"angle":90,"sats":9,"speed":42,"event_io":239,"io":{"239":1}}]'::jsonb);
```

### `core.operating_day(p_at timestamptz) returns date`
Nairobi operating day (03:00 to 03:00) a timestamp belongs to. Pure.

## Role `rada_api`

Staff actors need `identity.users.kind = 'staff'` with a role holding the named permission
(`identity.staff_permissions`). Tenant actors need an active `tenancy.memberships` row holding the
named permission (`tenancy.role_permissions`). Each procedure below lists its errors in the order the
checks run; the first failing check wins.

### Bootstrap actor

Until week 2 ships `identity`, migration `0004` seeds one staff user for `radactl`:

```
BOOTSTRAP_ACTOR = 00000000-0000-4000-8000-000000000001   (kind staff, role super, name "radactl bootstrap")
```

It is a real `identity.users` row, so audit rows reference it like any other actor. Once a real
`super` exists, disable it with `identity.user_set_status(<super>, BOOTSTRAP_ACTOR, 'disabled')`; after
that every call with it raises `RD403 actor_disabled`.

### `devices.add_to_stock(p_actor uuid, p_imei text, p_model text, p_sim text, p_plate text default null) returns devices.device_t`
Staff `inventory_edit`. IMEI must be 15 digits (`RD400 imei_invalid`) with a valid Luhn check digit
(`RD400 imei_check_digit`); `p_model` must exist in `devices.profiles` (`RD400 model_unknown`);
`p_sim` is null or 18 to 22 digits (`RD400 iccid_invalid`). A new IMEI is created in status `stock`.
An existing IMEI in status `stock` is updated (sim, plate: new value or keep the old one); any other
status raises `RD409 device_not_in_stock`. Clears the IMEI from `rejected_connections`. Audit
`devices.stock_added`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `imei_invalid`,
`imei_check_digit`, `iccid_invalid`, `model_unknown`, `device_not_in_stock`.

### `devices.mark_commissioned(p_actor uuid, p_imei text) returns void`
Staff `inventory_edit`. Sets `commissioned_at = now()` (parity with the old `allowed.commissioned_at`
until `install.job_activate` exists). `RD404 device_unknown`. Audit `devices.commissioned`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `device_unknown`.

### `devices.enqueue_command(p_actor uuid, p_tenant uuid, p_imei text, p_text text, p_source text) returns bigint`
Returns the command id. Text is trimmed and must be 1 to 1000 chars (`RD400 command_length`) of
printable ASCII (`RD400 command_not_ascii`); `p_source` is 1 to 32 chars (`RD400 source_invalid`).
With `p_tenant`: the actor needs `commands_send` in that tenant, the package must have `remote_commands`
(`RD403 feature_off`, after the membership), the device must belong to it
(`RD404 device_not_found` otherwise) and the command verb (first word, lower-cased) must be in
`devices.command_verbs` with `tenant_allowed` (`RD403 command_not_allowed`; the seeded list is
`getinfo getgps getver getstatus getparam getio getrecord battery`). A tenant's `getparam` names one or more
`;`-separated parameter ids (digits, spaces around them allowed), each on `devices.tenant_readable_params`, else
`RD403 param_not_allowed`: that table is policy data (seeded 800, 1002, 2001, 2010) and refuses 3003, 3004 and 802,
the SMS login, SMS password and Bluetooth PIN. With `p_tenant = null`: staff
`inventory_edit`, any verb, any device, never gated by package (`RD404 device_unknown`). A retired device raises
`RD409 device_retired`. The command inherits the device's `tenant_id`. Audit `devices.command_enqueued`, its
`command` masked by `devices.mask_secrets`. The stored text stays as written while the command is `queued`, for
the listener; from any other state (a trigger, `devices.commands_mask`) the text and the tracker's answer are stored
masked, and `post_migrate.sql` runs `devices.scrub_command_secrets()` over rows stored before.
Errors in order: `command_length`, `command_not_ascii`, `source_invalid`, then tenant path
`actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`,
`device_not_found`, `command_not_allowed`, `param_not_allowed`, `device_retired`; staff path `actor_unknown`,
`actor_disabled`, `not_staff`, `permission_denied`, `device_unknown`, `device_retired`.

### `devices.cancel_command(p_actor uuid, p_id bigint) returns boolean`
`true` only when the command was `queued` and is now `cancelled`; `false` when it is in any other
state. Visibility: staff `inventory_edit` see every command; a tenant member sees commands whose
`tenant_id` they belong to and needs `commands_send`; otherwise `RD404 command_not_found`.
Audit `devices.command_cancelled`.
Errors in order: `actor_unknown`, `actor_disabled`, `command_not_found` (no row, or a tenant command
the actor is not a member of, or a stock-device command for a non-staff actor), `permission_denied`.

### `devices.get_command(p_actor uuid, p_id bigint) returns devices.command_t`
Same visibility rule as `cancel_command` with permission `devices_view` for a member and `inventory_view` for staff.
Errors in order: `actor_unknown`, `actor_disabled`, `command_not_found`, `permission_denied`.

### `devices.list_commands(p_actor uuid, p_imei text, p_limit integer default 20) returns setof devices.command_t`
Staff `inventory_view`. `p_imei = null` lists across devices. Newest first, `p_limit` clamped to 1..500.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`.

### `devices.list_devices(p_actor uuid, p_filter jsonb default '{}') returns setof devices.device_t`
Staff `inventory_view`. Filter keys, all optional: `status` (text), `tenant_id` (uuid), `online`
(bool), `imei` (prefix), `plate` (prefix, case-insensitive), `q` (up to 16 characters: any part of the IMEI or
plate, any case, spaces ignored, compared as literal text), `after_imei` (0..15 digits), `limit` (held to 1..1000,
default 200), `offset`. Unknown or mistyped keys raise `RD400 filter_invalid`. Always in imei order, the one order
that holds still while trackers report, so a walk by `offset`, or by `after_imei` (`''` for the first page; the next
page passes the last imei returned), neither skips nor repeats a tracker heard between pages.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `filter_invalid`.

### `devices.devices_count(p_actor uuid, p_filter jsonb default '{}') returns bigint`
How many trackers the same filter reaches; its `limit` and `offset` are checked and then ignored. Access and errors
as `devices.list_devices`.

### `devices.list_rejected(p_actor uuid) returns setof devices.rejected_t`
Staff `inventory_view`. Newest `last_seen` first, 500 rows.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`.

### `devices.get_profile(p_model text) returns devices.profile_t`
Configuration profile for a tracker model (`FMB140`, `FMB150`): `params` is `{"<param id>": "<value>"}`.
Errors: `profile_not_found` (RD404). Also granted to `rada_worker`.

### `devices.set_profile(p_actor uuid, p_model text, p_name text, p_params jsonb) returns void`
Staff `inventory_edit`. Upserts the profile; `p_params` must be an object whose keys are digits and
whose values are strings (`RD400 profile_invalid`). Audit `devices.profile_set`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `profile_invalid`.

### `devices.clear_quarantine(p_actor uuid, p_imei text, p_accept_iccid boolean default false, p_expected_iccid text default null) returns void`
Staff `inventory_edit`. Clears `quarantined`; with `p_accept_iccid` the last attested ICCID becomes the
inventory ICCID. Rows already stored as quarantined stay flagged. `p_expected_iccid` is the attested ICCID the
clerk was shown: with `p_accept_iccid`, one that is distinct from the attested ICCID under the row lock (a newer
attestation, or none) refuses `attestation_changed` and writes nothing; with `p_accept_iccid` and a null one it
refuses `expected_iccid_required`; without `p_accept_iccid` it is not read. Audit `devices.quarantine_cleared`, meta
`{imei, accepted_iccid, attested_iccid, previous_iccid}`, plus `expected_iccid` only with `p_accept_iccid`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `expected_iccid_required`
(RD400), `device_unknown`, `attestation_changed` (RD409), `iccid_in_use` (RD409).

### `devices.assign_to_fleet(p_actor uuid, p_imei text, p_tenant uuid) returns devices.device_t`
Staff `inventory_edit`, behind `POST /staff/devices/{imei}/assign`; since 2026-10-30. Puts a `stock` unit with no
fleet into an active fleet, so its owner can link it to a vehicle (`fleet.vehicle_link_device`). Allocates as
`install.job_activate` does: status `online` when the unit is online now, else `assigned`; its `telemetry.latest`
row joins the fleet when it had none. A unit already in a fleet is never moved. Audit `devices.device_allocated`
(tenant the fleet, meta `{imei, from: "stock", by: "staff"}`). Returns the updated row.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `tenant_not_found` (RD404),
`tenant_inactive` (RD403), `device_unknown` (RD404), `device_not_in_stock` (RD409: not `stock`, or in a fleet).

### `devices.correct_records(p_actor uuid, p_corrections jsonb, p_reason text) returns setof devices.device_t`
Staff `inventory_edit`, behind `radactl devices correct` and `radactl devices swap`; since 2026-11-22. Corrects the
inventory SIM and plate of 1 to 10 trackers in one transaction, so SIMs crossed at fitting can be swapped under the
unique ICCID. `p_corrections` is an array of objects, one per tracker: `imei` and at least one of `sim_iccid` and
`plate` (the value to set), each beside `expected_sim_iccid` or `expected_plate` (the value the clerk read; JSON null
means none). Only the fields given change. ICCIDs are null or 18 to 22 digits; plates are null or pass
`fleet.plate_ok` and are compared and stored as `fleet.plate_norm` spells them. `p_reason` is 1 to 200 characters
after trimming. Every row is locked in IMEI order first. A field that is neither its expected value nor already its
target refuses `records_changed` and nothing is written; a field already at its target is left alone, so a repeated
call writes and audits nothing more. Quarantine and the attested ICCID are not touched. Audit
`devices.records_corrected` per tracker that changed, tenant its fleet, meta `{imei, attested_iccid, reason, batch}`
(`batch` the IMEIs of the call, in order) plus `sim_iccid: {from, to}` and `plate: {from, to}` for the fields that
changed. Returns every tracker of the call as it now is, in call order.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `reason_invalid` (RD400),
`corrections_invalid` (RD400: not 1 to 10 objects, an entry without a string `imei` or without a field, a value
without its `expected_` key or the reverse, an unknown key, a value that is not a string or null, an IMEI twice),
`iccid_invalid` (RD400), `plate_invalid` (RD400), `device_unknown` (RD404), `records_changed` (RD409),
`iccid_in_use` (RD409: a tracker outside the call holds a target SIM, or one SIM is given to two trackers).
```sql
select imei, sim_iccid from devices.correct_records('<staff id>', '[
  {"imei": "354002395012527", "expected_sim_iccid": "<its SIM now>", "sim_iccid": "<the other one>"},
  {"imei": "354002395012717", "expected_sim_iccid": "<the other one>", "sim_iccid": "<its SIM now>"}
]', 'SIMs crossed at fitting');
```

### `telemetry.latest_for_tenant(p_actor uuid, p_tenant uuid) returns setof telemetry.latest_t`
Member with `devices_view`. One row per device assigned to the tenant, with its latest position if
any. A `member` role with a `vehicle_scope` sees only devices whose `plate` is in the scope.
RLS on `telemetry.latest` and `devices.devices` is active inside the call.
Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`.

### `audit.list_for_tenant(p_actor uuid, p_tenant uuid, p_limit integer default 100) returns table(id bigint, at timestamptz, actor uuid, what text, meta jsonb)`
Member with `audit_view`. Newest first; `p_limit` clamped to 1..1000.
Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`.

### `audit.list_all(p_actor uuid, p_tenant uuid, p_who uuid, p_what text, p_before bigint, p_limit integer) returns table(id bigint, at timestamptz, actor uuid, tenant uuid, what text, meta jsonb)`
Staff with `audit_view_all` (super only), behind `GET /staff/audit`; since 2026-10-30. The whole log, newest first
by id: `p_tenant` keeps one tenant (null: every tenant and the platform's own rows), `p_who` one actor, `p_what` an
exact action, or a prefix when it ends in a dot (`payments.`), matched by `left()`, never LIKE. `p_before` is the
last id of the previous page. `RD400 filter_invalid` for a `p_what` outside `^[a-z0-9_.]{1,64}$` or a `p_limit`
outside 1..500 (refused, not clamped). Each answered call writes one `audit.viewed` row after the read (actor the
staff member, tenant `p_tenant`, meta the filters and the row count), so a page never holds its own trace and a
fleet's own `audit.list_for_tenant` shows that Rada staff read its log.

### `core.operating_day(p_at timestamptz) returns date`, `core.operating_day_bounds(p_day date) returns (start_at, end_at)`
Pure helpers.

### `telemetry.latest_for_device(p_actor uuid, p_imei text) returns telemetry.latest_t`
One device with its latest position. Staff `inventory_view` see any device; a tenant member sees a
device of a tenant they hold `devices_view` in and, for a `member` with a `vehicle_scope`, only a
plate in that scope; any other device raises `RD404 device_not_found`. A device without a position
yet returns the device columns with null position columns.
Errors in order: `actor_unknown`, `actor_disabled`, `imei_invalid`, `device_not_found`, `permission_denied`.

### `telemetry.positions_for_device(p_actor uuid, p_imei text, p_since timestamptz, p_limit integer default 500) returns setof telemetry.position_t`
Positions of one device strictly after `p_since`, oldest first, same visibility rule and errors as
`latest_for_device`. `p_limit` is clamped to 1..5000 and the page may extend past it to the end of an
equal-time group, so the caller continues from the `time` of the last row (same rule as
`positions_since`). Quarantined rows are included and flagged.

## Role `rada_api`: identity, tenancy and abuse controls

Consumed by the security track (`rada/identity/pg_store.py`). Return shapes: a procedure that yields
one value returns a scalar (`call_value`, null when nothing); one that yields several columns returns
`table(...)` with zero rows when there is nothing (`call_one` gives `None`); lists return `setof`.
Every hash is hex SHA-256 text computed by the app; the database never sees a code, token, password or
secret in clear. Outcome columns are short machine strings; a procedure raises only for malformed
input or a permission problem, never for a wrong credential.

### Permission matrix

`identity.permission_matrix(kind, role, perm)` is the single seeded source of every permission, with
the names of `docs/security/interfaces.md` section 2: kinds `owner_user` (roles `owner manager viewer
member`), `staff` (`super ops finance support`), `technician` (`in_house contractor`) and
`support_grant` (role `support_grant`, the read-only set a staff actor holds inside a tenant under an
active grant). `identity.assert_staff` and `tenancy.assert_member` read it. The staff set also carries
`customers_edit` (super, ops) for creating customers, tenants and transfers; it is published here as a
contract change for the security track to add to `rada.identity.policy`.

### `identity.list_role_permissions() returns table(kind text, role text, permission text)`
The whole matrix, ordered by kind, role, permission, for `tests/security/test_policy_matrix.py`.

### `tenancy.assert_member` under a support grant
A staff actor holding `fleet_view_granted` with an active `tenancy.support_grants` row for the tenant
passes `tenancy.assert_member(p_staff, p_tenant, p_perm)` for the `support_grant` permissions
(`fleet_view payments_view devices_view`) with role `support_grant` and no vehicle scope, so every
tenant read procedure works under a grant without a second code path. The app records each such
request with `tenancy.support_view_record`.

### `tenancy.assert_member` under a staff super
A staff actor whose `identity.staff_role_of` is `super` passes `tenancy.assert_member(p_staff, p_tenant, p_perm)`
for every permission the matrix lists under kind `owner_user`, in any active tenant, with no support grant and no
membership, with role `super_admin` and no vehicle scope. The check sits before the membership lookup, so super
power wins over the actor's own membership rather than being narrowed by it. The context is still
`app.tenant_id = p_tenant` with `app.bypass_rls = off`, so RLS keeps every read inside that one tenant; a tenant
that is not `active` is still refused (`tenant_inactive`) and a tenant id that does not exist is `not_a_member`.
The call also sets `app.actor_role = 'super_admin'` for the transaction, and `audit.record` folds
`by: super_admin` into `meta` on every row written while it is set, so the fleet's own activity list shows what was
done under that power. Every other `assert_member` call clears the mark at entry. No `identity.permission_matrix`
rows exist for `super_admin`: the matrix and `rada.identity.policy` are unchanged, and the seed contract test is
unaffected.

### Users

#### `identity.user_create(p_actor uuid, p_kind text, p_phone text, p_email text, p_name text, p_role text) returns uuid`
Staff. `owner_user` needs `customers_edit` (phone required, E.164 `+254` and 9 digits); `technician`
needs `technicians_edit` (phone required, `p_role` `in_house` or `contractor`); `staff` needs
`staff_manage` (email required, lower-cased, `p_role` `super ops finance support`). Audit `identity.user_created`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `kind_invalid`,
`role_invalid`, `phone_invalid`, `email_invalid`, `name_invalid`, `phone_in_use`, `email_in_use`.

#### `identity.user_get(p_actor uuid, p_user uuid) returns identity.user_t`
Self, or staff `customers_view`. `RD404 user_unknown`. Never a hash or secret. A read of another user writes one
`users.viewed` audit row after the read (actor the reader, tenant null, meta `{user}`); a self read and a refused
call write none. Supers read the trail through `GET /staff/audit?what=users.`.

#### `identity.users_list(p_actor uuid, p_filter jsonb default '{}') returns setof identity.user_t`
Staff `customers_view`. Keys: `kind`, `status`, `q` (any part of the phone, email or name, any case, matched
literally: `%` and `_` match themselves), `limit` (1..500, default 100), `offset` (a whole number from 0, default
0); unknown or mistyped keys `RD400 filter_invalid`. Newest first, the id settling equal times. Every answered call
writes one `users.listed` audit row after the read (actor the caller, tenant null, meta `{kind, status, q, limit,
offset, rows}`, `rows` the count returned); a refused call writes none.

#### `identity.users_count(p_actor uuid, p_filter jsonb default '{}') returns bigint`
Staff `customers_view`. How many users the filter of `identity.users_list` reaches, so a screen can offer every
page. `limit` and `offset` are checked and then ignored. Same errors as the list. Every answered call writes one
`users.counted` audit row after the read (meta `{kind, status, q, total}`), because a count answers the same
question as the list; a refused call writes none.

#### `identity.user_set_status(p_actor uuid, p_user uuid, p_status text) returns void`
Staff: `staff_manage` for a staff user, `technicians_edit` for a technician, `customers_edit` for an
owner user. `p_status` is `active` or `disabled`. Disabling revokes every session, step-up grant and
pending login of the user. A `super` cannot disable itself. The last active `super` cannot be disabled
(`RD409 last_super`), checked under the same advisory lock as `staff_role_set`, so two supers disabling each
other at once leave one. The bootstrap actor counts as a `super` while it is active. Audit `identity.user_status_set`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `status_invalid`, `user_unknown`,
`permission_denied`, `self_disable`, `last_super`.

#### `identity.user_contact(p_user uuid) returns table(phone text, email text, kind text, status text, roles text[])`
Zero rows when the user does not exist.

#### `identity.phone_change_begin(p_actor uuid, p_new_phone text, p_code_hash text, p_ttl interval) returns text`
Owner users and technicians. Outcomes `sent` (code stored for the new phone, 3 per hour per user),
`limited`, `phone_in_use`. Every begin counts against the limit before the number is looked up, so a taken number
is limited like a free one. `RD403 cooling_period` inside the 24 hours after a phone or device change (nothing
is counted), so a second change cannot replace the number the notice needs. `RD400 phone_invalid`. The app sends
the code to the new phone.

#### `identity.phone_change_complete(p_actor uuid, p_code_hash text) returns text`
`ok` (phone replaced, `cooling_until = now() + 24 h`, audit and event `identity.phone_changed`), `wrong`,
`expired`, `locked` (5 wrong, 30 min), `phone_in_use` (the number was taken meanwhile). With no code pending
(none begun, or the change already completed) every code is `expired` and nothing is counted, logged or changed,
so a completed change keeps the replaced number for the notice. Neither the audit row
nor the event carries a full number, only `old_last3` and `new_last3`; the worker gets the number to notify from
`identity.phone_change_notice`.

### OTP

#### `identity.otp_issue(p_phone text, p_ip text, p_code_hash text, p_ttl interval) returns table(outcome text, user_id uuid)`
In order: `locked` (the phone has an active verify lock), `phone_limited` (3 per hour), `ip_limited`
(20 per hour; both counters are consumed before the phone is looked up, so unknown phones cost the
same), `unknown_phone` (no active `owner_user` or `technician` with the phone), `sent` (the previous
code for the phone is replaced by `(code_hash, expires_at = now() + p_ttl)`; the wrong-attempt
counter is not reset by a resend). Writes `identity.login_events(kind 'otp_issue')`.
Errors: `phone_invalid` (RD400, not `+254` plus 9 digits).

#### `identity.otp_verify(p_phone text, p_code_hash text, p_ip text, p_user_agent text) returns table(outcome text, user_id uuid, kind text)`
Attempts are counted per phone whether or not a user exists. `locked` (5 wrong in the current lock
window; the lock lasts 30 minutes from the fifth and the counter resets when it ends), `unknown` (no
code or no active user), `expired`, `wrong`, `ok` (code consumed, counter cleared). Writes
`login_events(kind 'otp_verify')`. Errors: `phone_invalid`.

### Sessions

#### `identity.session_create(p_user uuid, p_kind text, p_token_hash text, p_refresh_hash text, p_access_expires_at timestamptz, p_idle_seconds integer, p_absolute_expires_at timestamptz, p_device_id uuid, p_trusted boolean, p_ip text, p_user_agent text) returns table(session_id uuid, new_device boolean)`
`p_kind` in `web mobile staff` (`RD400 kind_invalid`); hashes are 64 hex chars (`RD400 hash_invalid`);
`p_idle_seconds` 60..7776000 and the expiries after `now()` (`RD400 lifetime_invalid`). The user must
exist and be active (`RD404 user_unknown`). A mobile session needs `p_device_id` to be an `active`
device of the user (`RD404 device_unknown`). `new_device` is true when the user has no session created
in the last 90 days with the same `device_id` (mobile) or the same `user_agent` (web, staff). Writes
`login_events(kind 'session_create')`.
Errors in order: `kind_invalid`, `hash_invalid`, `lifetime_invalid`, `user_unknown`, `device_unknown`.

#### `identity.session_get_actor(p_token_hash text) returns setof identity.actor_t`
Zero rows when no session has this hash, or it is revoked, or `now()` is past `access_expires_at`,
`last_seen + idle_seconds` or `absolute_expires_at`, or the user is not active. Otherwise one row and
`last_seen` is bumped. `memberships` is a JSON array of `{"tenant_id", "role", "vehicle_scope"}` over
the user's active memberships (every tenant status; procedures refuse inactive tenants themselves).
`stepped_up_until` is null without an unexpired grant for this session; `stepped_up` mirrors it.
`staff_role` carries the technician role for technicians. One index probe on `token_hash`
(EXPLAIN-asserted).

#### `identity.session_refresh(p_refresh_hash text, p_new_token_hash text, p_new_refresh_hash text, p_access_expires_at timestamptz, p_device_secret_hash text, p_ip text, p_user_agent text) returns table(outcome text, session_id uuid, user_id uuid, kind text)`
`reused` (hash equals a session's `previous_refresh_hash`: that session is revoked now, its grants
deleted, audit `identity.refresh_reuse`, event `security.alert` rule `refresh_reuse`), `invalid` (no
match, revoked, past `absolute_expires_at`, or the user is not active), `device_mismatch` (mobile
session whose device is not active or whose secret hash differs; counted as a failure in
`login_events`), `rotated` (new hashes stored, old refresh hash kept in `previous_refresh_hash`,
`access_expires_at` and `last_seen` updated). Errors: `hash_invalid`.

#### `identity.session_revoke(p_actor uuid, p_session uuid) returns boolean`
True when the session exists, is not yet revoked and belongs to the actor or the actor is staff with
`staff_manage`; it is then revoked and its step-up grant deleted. False otherwise (an unknown or
foreign session is indistinguishable from a revoked one). Audit `identity.session_revoked`.
Errors: `actor_unknown`, `actor_disabled`.

#### `identity.sessions_revoke_all(p_actor uuid, p_user uuid) returns integer`
Self, or staff `staff_manage` (`RD403 permission_denied` otherwise). Revokes every live session of the
user, deletes its grants and pending staff logins, returns the number of sessions revoked. Audit
`identity.sessions_revoked_all`.

#### `identity.sessions_list(p_actor uuid) returns setof identity.session_t`
Live sessions of the actor, newest first. `trusted_until` is `absolute_expires_at` for a trusted
session, else null. Never a hash.

#### `identity.stepup_grant(p_session uuid, p_until timestamptz) returns void`
Upserts the grant bound to the session. `RD404 session_unknown` when the session is not live.

#### `identity.stepup_code_issue(p_session uuid, p_code_hash text, p_ttl interval) returns table(outcome text, phone text)`
`sent` (code stored for the session; the phone of the user is returned so the app can send it),
`limited` (3 per hour per session). `RD404 session_unknown`.

#### `identity.stepup_code_verify(p_session uuid, p_code_hash text) returns text`
`ok` (consumed), `wrong`, `expired`, `locked` (5 wrong, 30 minutes). `expired` also covers "no code was issued"
and "the session is no longer live": a session revoked or timed out between issuing a code and verifying it is
routine, and the caller does the same thing about it either way, so it is an outcome rather than a raise.

### Staff credentials

#### `identity.staff_password_verify_begin(p_email text, p_ip text) returns table(user_id uuid, password_hash text, locked_until timestamptz)`
Zero rows unless the email belongs to an active staff user with a password. The app runs a dummy
verify when there is no row so timing is uniform.

#### `identity.staff_password_verify_end(p_user uuid, p_ok boolean, p_ip text, p_user_agent text) returns timestamptz`
On `p_ok` the failure counter is cleared; otherwise one failure is counted and 10 failures in 15
minutes lock the account for 15 minutes. Returns the active `locked_until` or null. Writes
`login_events(kind 'staff_password')`. `RD404 user_unknown`.

#### `identity.staff_login_pending_create(p_user uuid, p_token_hash text, p_expires_at timestamptz) returns void`
#### `identity.staff_login_pending_get(p_token_hash text) returns uuid`
#### `identity.staff_login_pending_consume(p_token_hash text) returns uuid`
A pending login waiting for TOTP. `get` peeks, `consume` deletes; both return null when unknown or
expired. Expired rows are deleted on the next `create` for the same user.

#### `identity.staff_password_only(p_user uuid) returns boolean`
True when an active staff user with a password signs in by password alone, so the app creates the
session without the TOTP step. False for anything else.

#### `identity.staff_password_only_set(p_actor uuid, p_user uuid, p_on boolean) returns void`
Granted to no process role: only the host's admin connection (psql as postgres, by server root) calls it. `p_actor` needs
`staff_manage`. Audited `identity.staff_password_only_set`; a change raises `staff_trust_reset` with
`what = password_only`. `RD404 user_unknown`, `RD409 password_missing`. Office step-up still needs TOTP.

#### `identity.staff_totp_get(p_user uuid) returns table(secret_enc bytea, last_counter bigint)`
Zero rows when the user has no TOTP secret.

#### `identity.staff_totp_accept(p_user uuid, p_counter bigint) returns boolean`
False when `p_counter <= last_counter` (replay); true stores it. Writes `login_events(kind 'staff_totp')`.

#### `identity.staff_password_set(p_actor uuid, p_user uuid, p_hash text, p_keep_session uuid default null) returns void`
#### `identity.staff_totp_set(p_actor uuid, p_user uuid, p_secret_enc bytea) returns void`
Self (the app asserts step-up) or staff `staff_manage`; the target must be a staff user
(`RD404 user_unknown`). `password_set` revokes the sessions of the user except `p_keep_session`, which a
self-service change passes so the person is not signed out of the session they are using; `totp_set` resets
`last_counter`. Audit `identity.staff_password_set` / `identity.staff_totp_set`.
Errors in order: `actor_unknown`, `actor_disabled`, `permission_denied`, `user_unknown`, `hash_invalid`.

#### `identity.staff_password_link_issue(p_actor uuid, p_user uuid, p_token_hash text, p_expires_at timestamptz) returns table(email text, name text)`
`staff_manage` (the API also asks a step-up). Opens a single-use first-password link for an active staff user with an
email and no password, voiding any link of theirs still open; `p_token_hash` is the hex sha256 of a token only the
email carries, `p_expires_at` within the next 72 hours. Returns where to send it. Audited
`identity.staff_password_link_issued` without the hash. Errors in order: `actor_unknown`, `actor_disabled`,
`not_staff`, `permission_denied`, `hash_invalid`, `lifetime_invalid`, `user_unknown`, `password_set` (RD409).

#### `identity.staff_password_link_peek(p_token_hash text) returns table(user_id uuid, email text, name text, expires_at timestamptz)`
Who an open link is for. `RD404 link_invalid` for every refusal alike (unknown, used, voided, expired, or the user is no
longer an active staff user without a password), so the answer never says which.

#### `identity.staff_password_link_redeem(p_token_hash text, p_hash text) returns uuid`
Sets the first password and spends the link, under locks on the user and then the link, so a link sets a password
once and never over one set meanwhile. The user's own act: no `staff_trust_reset`, `trusted_from` unchanged. Revokes
the user's sessions; audited `identity.staff_password_link_redeemed` as the user. `RD400 hash_invalid`, then
`RD404 link_invalid` as `staff_password_link_peek`.

#### `identity.staff_phone_set(p_actor uuid, p_user uuid, p_phone text) returns void`
Staff `staff_manage` gives a staff user the phone their security alerts are texted to
(`identity.security_alert_recipients`), or replaces it. There is no clear: null is `RD400 phone_invalid`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `RD404 user_unknown` (not a
staff user), `RD400 phone_invalid`, `RD409 phone_in_use` (another user holds it, including on a concurrent set).
Audit `identity.staff_phone_set` every time, as `{user_id, had_phone, changed}`, never with the number. A change raises
`staff_trust_reset` (medium, `what = phone`, `had_phone`, `trusted_from`); a replace also restarts the user's 72
hours, a first set from null does not. The same number again changes nothing and raises nothing.

#### `identity.staff_role_set(p_actor uuid, p_user uuid, p_role text) returns void`
Staff `staff_manage`. `RD400 role_invalid`, `RD404 user_unknown` (not a staff user),
`RD409 last_super` (demoting the last active `super`). There is no limit on how many supers are active. The database
is the arbiter. The actor's `staff_manage` is read under an advisory lock, so an actor demoted by a
concurrent call is refused `permission_denied`. Audit `identity.staff_role_set`.

### Mobile devices

#### `identity.pin_device_register(p_actor uuid, p_session uuid, p_device_id uuid, p_secret_hash text, p_name text, p_platform text) returns text`
Owner users and technicians (`RD403 not_mobile_user` for staff). Returns `active`, or `pending` for a
technician who already holds an active device: the row is stored as `pending` so staff can approve it
(the app answers `device_approval_required`; a raise here could not persist the pending row). Sets
`users.cooling_until = now() + 24 h` on `active`. `p_platform` is `android` or `ios`; `p_name` 1..60
chars. Audit `identity.device_registered`. A technician whose phone auto-approval
(`identity.phone_auto_approvals`, migration 0073) is still in date gets `active` instead of `pending`, as if staff
approved it: their other active or pending devices are locked, those devices' sessions are revoked and their step-up
grants dropped. Also audited `identity.device_auto_approved` with `{device_id, until, locked}`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_mobile_user`, `hash_invalid`, `platform_invalid`,
`name_invalid`, `device_exists`.

#### `identity.pin_device_verify(p_user uuid, p_device_id uuid, p_secret_hash text) returns boolean`
True when the device exists, belongs to `p_user`, is `active` and the secret hash matches, so another user
holding a phone and its secret cannot sign in on it. `p_user` is the user who proved their phone number
(OTP sign-in, PIN reset) or holds the session (step-up). Raises nothing.

#### `identity.pin_device_refusal(p_user uuid, p_device_id uuid, p_secret_hash text) returns text`
Why a device of `p_user` that holds this secret hash may not sign in: `pending` (waiting for staff
approval) or `locked` (declined, retired by approving another phone, or a PIN lockout). Null for an
unknown device, another user's device, a wrong hash or an `active` device, so only the device's own
user holding its own secret learns its state. `p_user` is the user who proved their phone number
(OTP sign-in) or holds the session (step-up). The app calls it only after `pin_device_verify`
returned false, to choose the refusal; it never lets a device in. Raises nothing.

#### `identity.pin_device_lockout(p_device_id uuid, p_secret_hash text) returns integer`
No actor: the device proves itself with its secret hash (0 when it does not). Marks the device
`locked`, revokes every session bound to it, returns the count. Audit actor null,
`identity.device_lockout`; event `security.alert` rule `pin_lockout`.

#### `identity.pin_device_approve(p_actor uuid, p_user uuid, p_device_id uuid) returns boolean`
Staff `technicians_edit`. A `pending` device becomes the single `active` one of the user; every other
`active` or `pending` device of the user is `locked` (the active ones lose their sessions), so a stale
registration can never later retire the approved phone; returns true. A device that is already
`active` returns false and writes nothing (no second audit row, `approved_at` kept). `RD404
device_unknown` when the device does not belong to the user; `RD409 user_disabled` when the user is
disabled; `RD409 device_not_pending` when it is `locked`, which only a fresh registration undoes.
Decided under the user's device lock. Audit `identity.device_approved` once per approval, with
`meta.locked` listing the devices it locked.

#### `identity.pin_device_decline(p_actor uuid, p_user uuid, p_device_id uuid) returns boolean`
Staff `technicians_edit`. A `pending` device becomes `locked`, so it can never sign in; the user's
active device and sessions are untouched; returns true. A device that is already `locked` returns
false and writes nothing. `RD404 device_unknown` when the device does not belong to the user; `RD409
device_not_pending` when it is `active`. A disabled user's device can be declined. Decided under the
user's device lock. Audit `identity.device_declined`, once per decline.

#### `identity.pin_devices_list(p_actor uuid, p_user uuid default null) returns setof identity.device_t`
Own devices, or any user's devices for staff `technicians_view`. Never the secret hash.

#### `identity.pin_devices_pending(p_actor uuid, p_user uuid default null, p_limit integer default 100) returns table(device_id uuid, user_id uuid, name text, platform text, created_at timestamptz, technician_name text, technician_phone text, technician_status text, total bigint)`
Staff `technicians_view`: technicians' `pending` devices, oldest first, at most `p_limit` (1..100,
else `RD400 limit_invalid`), optionally one technician's. Each row carries the technician's name,
phone and status, and `total` counts every match beyond the page. Never the secret hash; no audit
row (the same fields `install.technicians_list` shows).

#### `identity.push_token_set(p_actor uuid, p_session uuid, p_token text) returns void`
Stores the Expo push token (`^Expo(nent)?PushToken\[[A-Za-z0-9_-]{1,64}\]$`, `RD400 token_invalid`) of the device
`p_session` is bound to: a live mobile session of the actor on an active device it owns, else `RD403
not_mobile_session`. One token per device; a token another device holds moves to this one, so a handed-on phone
never gets the old user's alerts; a disabled token set again is live again. Audited `identity.push_token_set` only
when something changed, so the app may send it on every start.

#### `identity.push_token_clear(p_actor uuid, p_session uuid) returns boolean`
Forgets the token of the session's device before sign-out; works on a locked device too. `RD403
not_mobile_session` unless an unrevoked mobile session of the actor. Returns whether a token was removed; audited
`identity.push_token_cleared` when it was.

#### `identity.push_token_disable(p_token text, p_reason text) returns boolean`
`rada_worker`, no audit row: stops using a token Expo reported unregistered. `p_reason` is a code
`^[a-z][a-z0-9_]{0,63}$` (`RD400 reason_invalid`). Returns whether a live token was disabled.

### Account deletion (migration 0071)

#### `identity.deletion_request_open(p_actor uuid, p_reason text) returns table(id uuid, status text, reason text, requested_at timestamptz, due_by timestamptz, created boolean)`
An owner app or Fundi user asks for their account to be deleted (`POST /me/deletion-request`, behind a current
step-up). `p_reason` is trimmed, blank is none, at most 200 characters (`RD400 reason_invalid`); a staff account is
`RD403 not_mobile_user`. One open request per person: a repeat returns the open one with `created = false`.
`due_by` is `requested_at` plus 30 days. Every call revokes all the caller's live sessions (the calling one too)
with their step-up grants and deletes the push tokens of all their phones, so the app signs out after it. Audited
`identity.deletion_requested` only when created.

#### `identity.deletion_request_get(p_actor uuid) returns table(id uuid, status text, reason text, requested_at timestamptz, due_by timestamptz)`
The caller's open request, or no row (`GET /me/deletion-request`).

#### `identity.deletion_requests_list(p_actor uuid, p_after_requested_at timestamptz default null, p_after_id uuid default null, p_limit integer default 50) returns table(id uuid, user_id uuid, kind text, name text, phone text, email text, reason text, requested_at timestamptz, due_by timestamptz)`
Staff with `customers_view` read the open requests, oldest first (`RD403` from `assert_staff`). Keyset paged on
`(requested_at, id)`: pass the last row's pair for the next page, nulls for the first. `p_limit` 1..100
(`RD400 limit_invalid`).

#### `identity.deletion_request_complete(p_actor uuid, p_request uuid) returns table(id uuid, status text, decided_at timestamptz)`
Staff with `customers_edit` carry out an open request. The person's name, phone and email become null, the account
is disabled, their active memberships are removed, every session is revoked, their phones are locked and their push
tokens deleted. Trips, payments and billing stay with the tenant; the request row stays as the record with
`decided_by`. `RD404 deletion_request_not_found`; `RD409 deletion_request_state` when it is not open; `RD409
sole_owner` when the person is the active owner of a tenant that still has other active members (a lone owner is
erased and the tenant keeps its records). Audited `identity.deletion_completed` with the request and user ids and
the counts, never the erased details.

#### `identity.deletion_request_decline(p_actor uuid, p_request uuid, p_reason text) returns table(id uuid, status text, decided_at timestamptz)`
Staff with `customers_edit` decline an open request. `p_reason` is trimmed and required, 1..200 characters
(`RD400 reason_invalid`), stored as `decline_reason`. Same `RD404`/`RD409 deletion_request_state` as complete; the
account is untouched. Audited `identity.deletion_declined`.

### Phone auto-approval for store review accounts (migration 0073)

`identity.phone_auto_approvals` holds at most one switch per technician (`user_id`, `until`, `set_by`, `set_at`,
`until > set_at`). Off unless a row exists; a row past `until` has no effect and is left out of the list.
`identity.pin_device_register` reads it.

#### `identity.phone_auto_approve_set(p_actor uuid, p_user uuid, p_until timestamptz) returns table(user_id uuid, until timestamptz, set_at timestamptz)`
Staff with `technicians_edit` let one technician's new phones become active on registration until `p_until`.
`p_until` is required and in the future (`RD400 until_invalid`); `p_user` must be a technician (`RD404
technician_unknown`) who is active (`RD409 user_disabled`). A repeat replaces the date. Audited
`identity.phone_auto_approve_set` with `{user_id, until}`. No upper limit on the date: staff choose it.

#### `identity.phone_auto_approve_clear(p_actor uuid, p_user uuid) returns boolean`
Staff with `technicians_edit` switch it off. `true` when a switch was removed (audited
`identity.phone_auto_approve_cleared`), `false` when there was none (nothing written).

#### `identity.phone_auto_approvals_list(p_actor uuid) returns table(user_id uuid, name text, phone text, until timestamptz, set_at timestamptz)`
Staff with `technicians_view` read the switches still in date, soonest end first (`until`, `user_id`), at most 100.

### Abuse controls and alerts

#### `identity.rate_limit_hit(p_key text, p_window_seconds integer, p_limit integer) returns table(allowed boolean, count integer, retry_after integer)`
Exact sliding window over `identity.rate_limit_hits(key, at)`: hits older than the window are deleted
for the key, the hit is recorded when allowed, `retry_after` is the whole seconds until the oldest hit
leaves the window (at least 1 when refused, 0 when allowed). Keys are opaque strings 1..200 chars
(`RD400 key_invalid`); `p_window_seconds` 1..86400 and `p_limit` 1..100000 (`RD400 window_invalid`).
One index range scan per call (EXPLAIN-asserted). Also granted to `rada_worker`.

#### `identity.budget_hit(p_principal uuid, p_day date, p_limit integer) returns table(count integer, allowed boolean)`
Per-principal per-operating-day counter; counts the hit when under the limit.

#### `core.security_alert(p_rule text, p_severity text, p_subject text, p_payload jsonb) returns bigint`
`rada_api` and `rada_worker`. Appends event `security.alert` (aggregate `security:<rule>`) and an audit
row with actor null, returns the event id. `p_severity` in `low medium high critical`
(`RD400 severity_invalid`); `p_rule` 1..60 chars of `[a-z0-9_]` (`RD400 rule_invalid`).

### Tenants and members

#### `tenancy.tenant_create(p_actor uuid, p_kind text, p_name text, p_owner uuid) returns tenancy.tenant_t`
Staff `customers_edit`, or an owner user creating a tenant for itself (`p_owner = p_actor`). `p_kind`
in `sacco group owner`; `p_name` 1..120 chars; `p_owner` an active `owner_user`. Creates the tenant and
its single `owner` membership. Audit `tenancy.tenant_created`, event `tenancy.tenant_created`.
Errors in order: `actor_unknown`, `actor_disabled`, `permission_denied`, `kind_invalid`, `name_invalid`,
`user_unknown`.

#### `tenancy.tenant_get(p_actor uuid, p_tenant uuid) returns tenancy.tenant_t`
Member with `fleet_view` (support grant included) or staff `customers_view`. `RD404 tenant_not_found`.

#### `tenancy.tenants_list(p_actor uuid, p_filter jsonb default '{}') returns setof tenancy.tenant_t`
Staff `customers_view`. Keys `kind`, `status`, `q` (any part of the name, any case, up to 120 characters, matched
literally), `limit` (1..500, default 100), `offset` (a whole number from 0, default 0). Unknown or mistyped keys
raise `RD400 filter_invalid`. Newest first, the id settling equal times.

#### `tenancy.tenants_count(p_actor uuid, p_filter jsonb default '{}') returns bigint`
Staff `customers_view`. How many tenants the filter of `tenancy.tenants_list` reaches, so a screen can offer every
page. `limit` and `offset` are checked and then ignored. Same errors as the list.

#### `tenancy.tenant_set_status(p_actor uuid, p_tenant uuid, p_status text) returns void`
Staff `customers_edit`. `active suspended closed`. Audit and event `tenancy.tenant_status_set`.

#### `tenancy.customer_update(p_actor uuid, p_tenant uuid, p_name text, p_owner_name text, p_owner_email text) returns tenancy.tenant_t`
Staff `customers_edit`. Sets the tenant name and the owner's name and email in one transaction (names 1..120,
`RD400 name_invalid`; email lower-cased and trimmed, null or blank clears it, `RD400 email_invalid`, `RD409 email_in_use`).
The owner's phone is never changed here. `RD404 tenant_not_found`. Audit `tenancy.customer_updated` with before and after.

#### `tenancy.members_list(p_actor uuid, p_tenant uuid) returns setof tenancy.member_t`
Member with `fleet_view`. Active members with name and phone, owner first.

#### `tenancy.member_set_role(p_actor uuid, p_tenant uuid, p_user uuid, p_role text, p_vehicle_scope text[]) returns void`
Member with `team_manage`. `p_role` in `manager viewer member` (`RD400 role_invalid`; the owner changes
only through a transfer, `RD409 owner_immutable`); `p_vehicle_scope` is plates (normalised upper-case,
null = all). A scope with no plate in it (`{}` or blanks) is `RD400 vehicle_scope_empty`, never stored as all.
`RD404 member_not_found`. Audit `tenancy.member_role_set`.

#### `tenancy.vehicle_members_set(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_users uuid[]) returns void`
Member with `team_manage`. The vehicle-first counterpart of `member_set_role`: the vehicle plate is added to the
`vehicle_scope` of every member in `p_users` and removed from the other active members of the tenant. A member whose
scope is null sees every vehicle and is left null either way. A member left with no plate is stored as `{}`, meaning
no vehicle, never null. An empty `p_users` scopes nobody to the vehicle and is not an error; null is
`RD400 users_required`, so an omitted argument cannot clear the team. An id that is not an active member is
`RD400 member_unknown`, which is about the ids named, unlike the actor's own `RD403 not_a_member`. The vehicle comes
from `fleet.visible_vehicle`, so another tenant's vehicle, an unknown one, or one outside the actor's own scope is
`RD404 vehicle_not_found`, and the row is locked for the rewrite. Audit `tenancy.vehicle_members_set`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`,
`vehicle_not_found`, `users_required`, `member_unknown`.

#### `tenancy.member_remove(p_actor uuid, p_tenant uuid, p_user uuid) returns boolean`
Member with `team_manage`. False when there is no active membership; `RD409 owner_immutable` for the
owner. The membership becomes `removed`; when the user has no other active membership every session
of the user is revoked. Audit `tenancy.member_removed`.

#### `tenancy.invite_create(p_actor uuid, p_tenant uuid, p_phone text, p_role text, p_vehicle_scope text[], p_token_hash text) returns tenancy.invite_t`
Member with `team_manage`. Role `manager viewer member`; phone `+254` and 9 digits. Creates the
`owner_user` for the phone when none exists (so OTP can reach it), replaces any open invite for the
same tenant and phone, expires in 72 hours. `p_vehicle_scope` as in `member_set_role`: null = all, and a scope
with no plate in it is `RD400 vehicle_scope_empty`. The app sends the invite link. `RD409 already_member` when
the phone's user is already an active member. Audit `tenancy.invite_created`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`,
`role_invalid`, `phone_invalid`, `hash_invalid`, `vehicle_scope_empty`, `already_member`.

#### `tenancy.invite_accept(p_actor uuid, p_token_hash text) returns tenancy.membership_t`
The actor's phone must be the invited phone (`RD403 invite_phone_mismatch`); unknown, expired, revoked
or used hashes raise `RD404 invite_not_found`. Creates or reactivates the membership with the invited
role and scope. Audit `tenancy.invite_accepted`, event `tenancy.member_joined`.

#### `tenancy.invite_revoke(p_actor uuid, p_tenant uuid, p_invite uuid) returns boolean`
Member with `team_manage`. True when an open invite was revoked.

#### `tenancy.invites_list(p_actor uuid, p_tenant uuid) returns setof tenancy.invite_t`
Member with `team_manage`. Open invites, never the token hash.

### Support grants

#### `tenancy.support_grant_create(p_actor uuid, p_tenant uuid, p_until timestamptz) returns table(grant_id uuid, until timestamptz)`
Member with `support_grant` (the app asserts step-up). `p_until` between `now()` and `now() + 24 h`
(`RD400 until_invalid`). One active grant per tenant: a second call extends it and returns the same id.
Audit `tenancy.support_grant_created`.

#### `tenancy.support_grant_end(p_actor uuid, p_tenant uuid) returns boolean`
Member with `support_grant`. True when an active grant was ended. Audit `tenancy.support_grant_ended`.

#### `tenancy.support_grant_active(p_staff uuid, p_tenant uuid) returns table(grant_id uuid, until timestamptz)`
Staff `fleet_view_granted`; zero rows when no active grant.

#### `tenancy.support_view_record(p_grant uuid, p_staff uuid, p_what text) returns void`
Staff `fleet_view_granted`; the grant must be active (`RD404 grant_not_found`). One audit row
`tenancy.support_view` under the tenant, visible in the owner's activity list.

### Ownership transfers

#### `tenancy.ownership_transfer_start(p_actor uuid, p_tenant uuid, p_to_user uuid) returns tenancy.transfer_t`
The owner, with `ownership_transfer` (the app asserts step-up and no cooling). `p_to_user` an active
`owner_user` other than the actor (`RD404 user_unknown`, `RD400 self_transfer`); one open transfer per
tenant (`RD409 transfer_open`). Before the open check, an open transfer of this tenant that has passed its
expiry is cancelled and audited `tenancy.transfer_expired`, so a stale one never blocks a new start. Expires
after 7 days. Audit and event `tenancy.transfer_started`.

#### `tenancy.ownership_transfer_start_by_phone(p_actor uuid, p_tenant uuid, p_phone text) returns tenancy.transfer_t`
The owner, with `ownership_transfer` (the app asserts step-up and no cooling). The actor is checked as the owner
before the phone is resolved, so a non-owner never creates a user row. `p_phone` is `+254` and 9 digits
(`RD400 phone_invalid`); a number held by a staff or technician user is `RD409 phone_in_use`; a new number
creates the `owner_user` so the OTP path can reach it. Then performs the start, raising everything
`ownership_transfer_start` raises (including `RD400 self_transfer` for the owner's own number and
`RD404 user_unknown` for a disabled owner user).

#### `tenancy.ownership_transfer_accept(p_actor uuid, p_transfer uuid) returns tenancy.transfer_t`
By the target user (`RD404 transfer_not_found` otherwise). `RD409 transfer_state` unless `started`
or `confirmed`; `RD409 transfer_expired`. Completes when staff already confirmed.

#### `tenancy.ownership_transfer_confirm(p_actor uuid, p_transfer uuid) returns tenancy.transfer_t`
Staff `customers_edit` after the identity check. Completes when the target already accepted.
Completion: the old owner becomes `manager`, the target `owner`, status `completed`, audit and event
`tenancy.ownership_transferred`.

#### `tenancy.ownership_transfer_cancel(p_actor uuid, p_transfer uuid) returns boolean`
Either party or staff `customers_edit`. True when an open transfer was cancelled, false when it was already
cancelled or completed. An actor who is not a party gets `RD404 transfer_not_found`, exactly as for an id that
does not exist, so a transfer id cannot be probed.

#### `tenancy.ownership_transfers_list(p_actor uuid, p_tenant uuid) returns setof tenancy.transfer_t`
Member with `ownership_transfer` or staff `customers_view`. Newest first.

#### `tenancy.ownership_transfers_for_me(p_actor uuid) returns setof tenancy.transfer_t`
The open, unexpired transfers addressed to the actor (the incoming owner), newest first. Works before the actor
is a member of the tenant. `RD403 actor_unknown`, `actor_disabled`.

The `transfer_t` display fields (`expired`, `fleet_name`, the parties' names and phones) are filled by
`transfer_row` in full; the API shows a party's phone only to the audience allowed to see it (staff see both,
the owner sees the target's number, the target sees neither).

## Role `rada_worker`

### `core.events_claim(p_consumer text, p_limit integer default 100) returns table(id, aggregate, type, payload, created_at)`
Next events after the consumer's cursor, in commit-safe order (ADR-0032). Each event records the transaction
that wrote it; a claim delivers only events of transactions older than every transaction still writing, ordered
by that transaction and then by `id`. An open writer delays the events behind it and is never passed, so an
event that commits late is still delivered. Order is guaranteed within one transaction; across transactions it is
the order in which they began writing, usually but not always commit order, so a consumer that needs the latest
state reads it rather than inferring it from event order. The horizon is cluster-wide: an open writer in any
database on the cluster holds it. For the process roles the delay is bounded by their timeouts (statement 2 s,
5 s and 60 s for listener, api and worker; idle in transaction 30 s for api, 300 s for worker), and for any other
session on the database by its 5-minute idle-in-transaction limit; a migration or a restore into another database
on the same cluster holds delivery for its duration. So an event is not claimable the instant it commits, and a
test that appends and claims must wait for delivery. At-least-once: the cursor moves only in `events_ack` and
`events_park`. One claimer per consumer: while another transaction holds the consumer's cursor the claim returns
no rows at once, which looks like an empty queue. The claim remembers the last event it delivered, which bounds
`events_ack` and `events_park`. A claim never registers: an unregistered consumer is `RD404 consumer_unknown`, so
register with `events_register` before the first claim. A held cursor and a missing one stay distinct: the first
returns no rows, the second raises. After a dump is restored into a new cluster, the migrate (in one
go) or each claim and prune (10000 events per call) rebases the outbox: every pending event and every event written
since stays after each cursor, at the cost of redelivering a few acked ones (ADR-0032 amendments). Until the last
restored event is rewritten a claim returns no rows and the prune deletes nothing; appends are never blocked.

### `core.events_ack(p_consumer text, p_last_id bigint) returns void`
Moves the cursor to that event (its transaction and `id`); never backwards, and never past the last event a claim
delivered to this consumer. Any other id (unknown, not yet claimed, or behind the cursor) is ignored, so a stray id
cannot skip events no claim handed out. An ack before the consumer's first claim, or after a restore's rebase and
before the next claim, is ignored the same way. An unregistered consumer is `RD404 consumer_unknown`.

### `core.events_backlog() returns table(consumer text, last_id bigint, backlog bigint, oldest_pending timestamptz, parked bigint)`
Per consumer: the `id` of the last acked event, how many committed events are past the cursor (deliverable or
still waiting for an older writer), the creation time of the next one in delivery order, and how many of its
events are parked waiting for an operator. A row released to `retry` is not counted, so an alert on `parked > 0`
clears once somebody acts. For metrics and `ops.health`; a backlog that grows while the worker runs means a long
open writer.

### `core.job_prune_events(p_keep interval default '7 days', p_limit integer default 10000) returns bigint`
Deletes events that every registered consumer has acked (on the cursor pair) and that are older than `p_keep`,
at most `p_limit` (1..100000, `RD400 limit_invalid`) per call, so one call is a short write and never holds the
outbox horizon for long. Returns the count; call again while it equals `p_limit`. With no consumer registered it
deletes nothing. A parked event is kept, however old, until its park ends or its consumer is retired.

### `core.events_register(p_consumer text, p_start text) returns void`
Makes a consumer known; a cursor row is a registration, and every registered consumer holds back the prune.
`p_start` is required: `head` delivers every event still kept, `tail` starts after the newest event a claim could
deliver now (an event of a writer still open comes after it, so nothing that commits late is lost). Register every
business consumer with `head`: its handlers are idempotent, and `tail` would skip whatever was appended before its
first start. Registering again is a no-op and never moves the cursor. The name matches
`^[a-z][a-z0-9_.:-]{0,63}$` (`RD400 consumer_invalid`, also enforced on the table); a start other than those two, or null, is `RD400 start_invalid`.

### `core.events_park(p_consumer text, p_event_id bigint, p_attempts integer, p_error text) returns void`
Sets aside an event the consumer's handler keeps failing on and moves the cursor past it, in one transaction, so
the stream goes on. From the stream only the consumer's next event, and one a claim delivered, can be parked
(`RD409 park_not_head`), so a park never skips an event no handler saw. `p_attempts` is 1..1000
(`RD400 attempts_invalid`); `p_error` is the failure's code, never its message, matching `^[a-z][a-z0-9_]{0,63}$`
(`RD400 error_invalid`); an unregistered consumer is `RD404 consumer_unknown`. An event this consumer already
parked may be parked again from anywhere: one in `retry` goes back to `parked` with the new attempts and error (a
failed retry), and a repeat of a park that landed changes nothing. If such an event is also the head again (a
restore's rebase can deliver it twice), the cursor moves past it too.

### `core.events_parked_list(p_consumer text default null, p_limit integer default 100) returns table(consumer text, event_id bigint, aggregate text, type text, attempts integer, error text, state text, parked_at timestamptz, created_at timestamptz)`
Parked (`parked`) and released (`retry`) events, oldest park first, for one consumer or all (null); `p_limit`
1..1000. No payload: the list is for deciding on an unpark, and a payload can carry personal data.

### `core.events_unpark(p_consumer text, p_event_id bigint) returns void`
Releases a parked event to its consumer's retry channel (state `retry`); the cursor never moves back. No such park
is `RD404 parked_not_found`; unparking one already in `retry` is a no-op. Each release is audited
(`core.events_unpark`, with the consumer, the event and its attempts).

### `core.events_claim_unparked(p_consumer text, p_limit integer default 100) returns table(id, aggregate, type, payload, created_at)`
The consumer's events in `retry`, in the shape of `events_claim`, in delivery order. They arrive out of stream
order: a handler acts on one event or on current state. Read-only and at least once: a row stays in `retry` until
`events_parked_done`, or goes back to `parked` through `events_park`. There is no claim marker on this channel:
two retry passes for one consumer get the same rows, so the one-claimer rule of `events_claim` covers it too. An
unregistered consumer is `RD404 consumer_unknown`.

### `core.events_parked_done(p_consumer text, p_event_id bigint) returns void`
A retried event was handled, so its park ends. Only a row in `retry` ends; one still `parked` is
`RD409 park_not_retrying`, so a park nobody released cannot be cleared by mistake. A repeat is a no-op. An
unregistered consumer is `RD404 consumer_unknown`.

### `telemetry.positions_since(p_imei text, p_after_time timestamptz, p_limit integer default 500) returns setof telemetry.position_t`
Non-quarantined positions with `time > p_after_time`, ordered by `(time, seq)`. If the `p_limit`-th
row shares its `time` with following rows, those are included too, so a cursor on the last row's
`time` never skips a row. Uses the `(imei, time, ...)` index (EXPLAIN-asserted in pgTAP).

### `telemetry.job_ensure_partitions(p_months_ahead integer default 3) returns integer`
Creates the missing monthly partitions of `telemetry.positions` and `telemetry.raw_packets` from the
current UTC month to `p_months_ahead` months ahead. Returns the number created. Raises
`RD409 default_partition_not_empty` if rows for a month to be created already sit in the default
partition (see `docs/runbooks/db-partition-maintenance.md`). Also run by `db/post_migrate.sql`.

### `telemetry.job_apply_retention(p_keep_months integer default 13, p_keep_raw_months integer default 3) returns integer`
Detaches and drops position partitions older than `p_keep_months` and raw-packet partitions older
than `p_keep_raw_months` (whole months, by partition name). Returns the number of partitions dropped. Minimum keep
is 1 month (`RD400 retention_invalid`). Device events are not deleted here: see the next procedure.

### `telemetry.job_prune_device_events(p_keep_months integer default 13, p_limit integer default 10000) returns integer`
Deletes at most `p_limit` (1..100000, `RD400 limit_invalid`) device events older than `p_keep_months` (the
positions' setting and cut-off, whole months; below 1 is `RD400 retention_invalid`) and returns how many; repeat
while it returns the limit. Its own transaction, so no long delete runs under the parent lock a partition detach
holds to commit. A BRIN on `time` (migration 0049) keeps a call with nothing old from reading every event.

### `telemetry.partition_status() returns table(relation text, partitions integer, months_ahead integer, default_rows bigint)`
Headroom per partitioned table. Alert when `months_ahead < 2` or `default_rows > 0`.

### `devices.job_prune_rejected(p_older_than timestamptz, p_limit integer default 10000) returns integer`
Deletes at most `p_limit` (1..100000, `RD400 limit_invalid`) rejected-connection rows not seen since
`p_older_than`, oldest first, and returns how many; repeat while it returns the limit. The cut-off is held
to at most a day ago, so a future or too-recent one keeps the last day; a null deletes nothing. A row a retried
scanner refreshed while the prune waited on it is kept, since the cut-off is checked again on the row deleted.

### `identity.rate_limit_hit(p_key text, p_window_seconds integer, p_limit integer)`
Same procedure as for `rada_api` (webhook and job rate classes).

### `identity.job_prune_rate_limits(p_keep interval default '1 day', p_limit integer default 10000) returns table(hits integer, budgets integer)`
Deletes at most `p_limit` (1..100000) rate-limit hits older than `p_keep`, and at most as many per-day budgets
of operating days before `core.operating_day(now() - p_keep)`. `p_keep` is 1 to 30 days: under a day would
reopen a live daily limit. `RD400 window_invalid`, `limit_invalid`. Daily; repeat while either column returns
the limit.

### `identity.job_prune_login_events(p_keep interval default '90 days', p_limit integer default 10000) returns integer`
Deletes at most `p_limit` (1..100000) login events older than `p_keep` (30 to 730 days) and returns how many.
`RD400 window_invalid`, `limit_invalid`. Daily; repeat while it returns the limit.

### `identity.phone_change_notice(p_user uuid) returns table(old_phone text, new_phone text, completed_at timestamptz)`
The number a phone change replaced, for the notice to the old number. Driven by the `identity.phone_changed`
event, which carries the user id and no full number. Zero rows unless that user has a completed change on file;
the row survives until the next change, so delivery is at-least-once like every other outbox consumer.

### `identity.security_alert_recipients(p_users uuid[] default null) returns table(user_id uuid, phone text)`
Who the security notice consumer texts about a `security.alert`. Active staff among `p_users` (the alert's
`notify`), or every active super when `p_users` is null; by user id. A disabled, unknown or non-staff id is dropped,
and an empty array returns no rows (the worker passes null for an empty `notify`). `phone` may be null: staff sign
in by email, and the worker logs those users by id. Raises nothing.

### `identity.login_events_since(p_since timestamptz, p_limit integer default 1000) returns table(id bigint, at timestamptz, kind text, outcome text, user_id uuid, phone_last3 text, ip text, user_agent text, meta jsonb)`
For the detection job: events with `id` order after `p_since`, oldest first, `p_limit` clamped to 1..10000.

### `core.security_alert(p_rule text, p_severity text, p_subject text, p_payload jsonb) returns bigint`
Same as for `rada_api`.

### `devices.get_profile(p_model text)`
See the API section.

### `core.operating_day`, `core.operating_day_bounds`
Pure helpers.

## Role `rada_api`: fleet

Vehicles are the unit the owner thinks in; devices are inventory. A vehicle carries its payment target and its
device link as **effective-dated** rows, never as a mutable column, because money is matched against the target
that was in force when the payment arrived and a trip is attributed to the device that was on the vehicle then.
Closing a row and opening a new one is therefore the only way either changes, and history is never rewritten.

Vehicle visibility is the same rule everywhere in this section: a member with a `vehicle_scope` sees only
vehicles whose plate is in that scope, and a vehicle outside it is `RD404 vehicle_not_found`, never a permission
error. A staff actor under an active support grant reads what the grant allows (`fleet_view`, `payments_view`,
`devices_view`) and writes nothing.

### `fleet.vehicle_create(p_actor uuid, p_tenant uuid, p_plate text, p_model text default null) returns fleet.vehicle_t`
Member with `vehicles_edit`. `p_plate` is normalised to upper case with single spaces and must be 2 to 16
characters of letters, digits, spaces or dashes (`RD400 plate_invalid`); a plate belongs to one vehicle across
the whole system (`RD409 plate_in_use`). `p_model` is free text up to 60 characters. The vehicle starts
`active` with no payment target and no device. Audit `fleet.vehicle_created`, event `fleet.vehicle_created`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`,
`plate_invalid`, `model_invalid`, `plate_in_use`.

### `fleet.vehicle_get(p_actor uuid, p_tenant uuid, p_vehicle uuid) returns fleet.vehicle_t`
Member with `fleet_view`. `RD404 vehicle_not_found` for an unknown vehicle, one of another tenant, or one
outside the actor's vehicle scope.

### `fleet.vehicles_list(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}') returns setof fleet.vehicle_t`
Member with `fleet_view`. Filter keys, all optional: `status` (text), `q` (any part of the plate, any case, spaces
ignored, matched as literal text), `with_device` (bool), `limit` (1..1000, default 200), `offset` (a whole number
from 0, default 0). Unknown or mistyped keys raise `RD400 filter_invalid`. Ordered by plate. A scoped member sees
only their plates.

### `fleet.vehicles_count(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}') returns bigint`
Member with `fleet_view`. How many vehicles the filter of `fleet.vehicles_list` reaches, so a screen can offer every
page of it. `limit` and `offset` are checked and then ignored. A scoped member counts only their plates. Same errors
as the list.

### `fleet.vehicle_update(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_model text default null, p_seats integer default null, p_clear text[] default '{}') returns fleet.vehicle_t`
Member with `vehicles_edit`. A PATCH: null leaves a field unchanged, and a field is emptied only by naming it in
`p_clear` (`model`, `seats`); a name outside those, or a field the same call also sets, is `RD400 clear_invalid`.
`p_model` is 1 to 60 characters after trimming (`RD400 model_invalid`, so a blank is refused rather than read
as a clear) and `p_seats` is 1 to 80 (`RD400 seats_invalid`). The plate never changes: a new plate is a new vehicle, because trips and payments already point at the old one.
Audit `fleet.vehicle_updated`.

### `fleet.vehicle_set_status(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_status text) returns void`
Member with `vehicles_edit`. `active`, `sold` or `retired` (`RD400 status_invalid`). Leaving `active` closes the
open device link and the open payment target as of now, so nothing keeps matching to a vehicle that is gone.
Audit `fleet.vehicle_status_set`, event `fleet.vehicle_status_set`.

### `fleet.vehicle_reassign(p_actor uuid, p_vehicle uuid, p_to_tenant uuid, p_reason text) returns fleet.vehicle_t`
Staff with `vehicle_reassign` (super only; the app also asserts step-up). Moves a vehicle from the fleet it is in
to another: the vehicle row, the open device link, the tracker row, `telemetry.latest`, the engine state and the
vehicle's learned night spots all come under the destination tenant, and the open payment target is closed, because
a till that belongs to the old owner must not keep collecting for a vehicle that has left. Of the tracker only
`tenant_id` moves, so a unit left `tamper` or `offline` keeps that status, unlike `devices.assign_to_fleet` where
`stock` to `assigned` is a real change of state. The queued and sent commands of that tracker are cancelled, since
a reply to one of them would otherwise be written against the fleet that no longer owns the vehicle.
History stays where it happened: trips, trip events and checkpoints, vehicle and odometer days, excursions,
payments and assignments, cash hand-ins, invoice lines, alerts, learned place visits, install records and stored
positions all keep the tenant they were written under, so the old fleet can still account for what it paid for and
the new one sees only its own time with the vehicle. `p_reason` is 1 to 200 characters
(`RD400 reason_invalid`), checked before any row is locked. An unknown destination is `RD404 tenant_not_found` and
one that is not `active` is `RD403 tenant_inactive`; an unknown vehicle is `RD404 vehicle_not_found`; the fleet it
already belongs to is `RD400 same_tenant`; a vehicle with a live trip is `RD409 trip_live` and nothing moves.
One audit row `fleet.vehicle_reassigned` against the destination tenant, meta
`{vehicle_id, from_tenant, to_tenant, plate, imei, commands_cancelled, reason}`, and event
`fleet.vehicle_reassigned` on `vehicle:<id>`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `reason_invalid`,
`tenant_not_found`, `tenant_inactive`, `vehicle_not_found`, `same_tenant`, `trip_live`.

### `fleet.staff_vehicles_list(p_actor uuid, p_filter jsonb default '{}'::jsonb) returns table(id, tenant_id, tenant_name, plate, model, seats, status, current_imei, device_since, payment_target_kind, payment_target_ref, created_at)`
Staff with `vehicle_reassign`, behind `GET /staff/vehicles`. One page of every fleet's vehicles for the office, each
with the name of the fleet holding it: the one vehicle read that crosses tenants, which is why the gate is the
permission that moves them and no permission was added for it. Filter keys `status`, `q` (any part of the plate or
of the fleet's name, any case, spaces ignored, up to 60 characters, literal text, so a `%` matches only itself),
`limit` (1..1000, default 200) and `offset`; anything else is `RD400 filter_invalid`. Plate order, which is unique
platform-wide, so a page boundary never skips or repeats a vehicle. The page is cut inside
`fleet.staff_vehicles_matching`, never by the caller, so a list across every fleet cannot be made to read every
vehicle. Read-only, nothing audited. `fleet.staff_vehicles_count(p_actor uuid, p_filter jsonb) returns bigint` is
the same filter's total across fleets, counted through the same matching function so the total can never describe a
different set from the page; its `limit` and `offset` are checked and then ignored.
Errors in order: `actor_unknown`, `actor_disabled`, `not_staff`, `permission_denied`, `filter_invalid`.

### `fleet.vehicle_set_payment_target(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_kind text, p_till text, p_paybill text, p_account_ref text, p_effective_from timestamptz default null) returns fleet.payment_target_t`
Member with `payment_target_edit`. The app asserts step-up and the cooling period, and the database is the
arbiter of the second: during the 24 hours after a phone or device change the call raises
`RD403 cooling_period`. `p_kind` is `till` or `paybill` (`RD400 kind_invalid`). For `till`, `p_till` is 5 to 9
digits and the other two are null; for `paybill`, `p_paybill` is 5 to 9 digits, `p_account_ref` is 1 to 20
characters of letters, digits, spaces, dashes or slashes, and `p_till` is null (`RD400 target_invalid`). A till
or a paybill-plus-account already in force for another vehicle raises `RD409 target_in_use`, because a payment
could not then be attributed. Since 0034, a till or paybill on Rada's own collection list
(`core.collection_shortcodes`, retired or not) raises `RD409 shortcode_reserved`, under the lock
`core.collection_shortcode_add` takes, so a number is never Rada's and a vehicle's at once.
`p_effective_from` defaults to `now()` and may not be in the past
(`RD400 effective_from_invalid`); the open row is closed at that instant and the new one opens there, so the two
never overlap. Setting the same target again is a no-op that returns the row in force. Audit
`fleet.payment_target_set` with both the old and the new target, event `fleet.payment_target_set`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`,
`cooling_period`, `vehicle_not_found`, `kind_invalid`, `target_invalid`, `effective_from_invalid`,
`target_in_use`, `shortcode_reserved`.

### `fleet.payment_target_current(p_actor uuid, p_tenant uuid, p_vehicle uuid) returns fleet.payment_target_t`
Member with `payments_view`. Zero fields when the vehicle has no target in force.

### `fleet.payment_targets_list(p_actor uuid, p_tenant uuid, p_vehicle uuid) returns setof fleet.payment_target_t`
Member with `payments_view`. Newest first, so the owner can see when the till changed and who changed it.

### `fleet.vehicle_link_device(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_imei text, p_effective_from timestamptz default null) returns fleet.vehicle_device_t`
Member with `vehicles_edit`. The device must be in the tenant's inventory and not retired, or
`RD404 device_not_found`; a device already linked to another vehicle raises `RD409 device_in_use`, and one
scanned on an install job still running checks `RD409 device_on_other_job` (the job's technician reads it until
the job ends; `install.job_activate` links its own unit). There is no
foreign key to `devices.devices` on purpose (ADR-0025: a constraint that references a forced-RLS table cannot
survive a restore), so the device is verified here. The open link of this vehicle is closed at
`p_effective_from`, which defaults to `now()` and may not be in the past. Linking the same device again is a
no-op. Audit `fleet.device_linked`, event `fleet.device_linked`.

### `fleet.vehicle_unlink_device(p_actor uuid, p_tenant uuid, p_vehicle uuid) returns boolean`
Member with `vehicles_edit`. `true` when an open link was closed, `false` when there was none. Audit
`fleet.device_unlinked`.

### `fleet.zone_set_create(p_actor uuid, p_tenant uuid) returns fleet.zone_set_t`
Member with `zones_edit`. Opens a `draft` zone set, copying the zones of the published set when there is one, so
editing starts from what is live. One draft per tenant: a second call returns the existing draft. Automatic zones
are copied with their keys, and the draft remembers the set it was copied from, so the publish can tell which of
them the owner removed or changed (section "Automatic zones").

### `fleet.zone_upsert(p_actor uuid, p_tenant uuid, p_zone uuid, p_name text, p_lat double precision, p_lon double precision, p_radius_m integer, p_main boolean default false) returns fleet.zone_t`
Member with `zones_edit`. Writes into the tenant's draft set, creating it when absent. `p_zone` null inserts,
otherwise it updates that zone (`RD404 zone_not_found`). `p_name` is 1 to 60 characters, `p_lat` is -90 to 90,
`p_lon` is -180 to 180, `p_radius_m` is 20 to 20000 (`RD400 zone_invalid`). `p_main` is this zone's own terminus
flag: an update sets it to what was sent (null keeps it), and the other zones are left alone, so a set may have
several main zones (since 2026-10-30; before, true moved the flag here and false left it). A trip that arrives at
a main zone closes as done. Audit `fleet.zone_upserted`.

### `fleet.zone_delete(p_actor uuid, p_tenant uuid, p_zone uuid) returns boolean`
Member with `zones_edit`. Only from the draft set (`RD409 zone_set_published`). Audit `fleet.zone_deleted`.

### `fleet.zone_set_publish(p_actor uuid, p_tenant uuid) returns fleet.zone_set_t`
Member with `zones_edit`. Publishes the tenant's draft: it must hold 1 to 200 zones
(`RD409 zone_set_empty`, `RD409 zone_set_too_large`) and at least one main zone (`RD409 main_zone_required`).
The set takes the next version for the tenant, the previously published set stays as history, and trips record
the version they were computed under. Audit `fleet.zone_set_published`, event `fleet.zone_set_published` so the
worker can recompute. Returns the published set.
Since 0046, under the tenant's zone set lock: an automatic zone of the copied set that the draft no longer holds is
recorded as removed, and one the draft changed as edited, so the system never brings it back or undoes the change;
then the draft's automatic zones are rebuilt from the layer and the checks run on the filled set. A tenant with no
automatic layer publishes exactly its draft.
Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`,
`zone_set_empty`, `zone_set_too_large`, `main_zone_required`.

### `fleet.zone_publish_one(p_actor uuid, p_tenant uuid, p_name text, p_lat double precision, p_lon double precision, p_radius_m integer, p_overnight boolean default null) returns fleet.zone_t`
Member with `zones_edit`. Names one area and makes it live at once: the next version is the published set's manual
zones and this one, filled and checked as `zone_set_publish` does. The zone is main, so trips start and end there,
unless vehicles sleep there (`p_overnight`; null asks the tenant's night spots). A draft left open is not published
and gains the zone, so publishing it later keeps the area. The same name, point and radius again returns the zone
already there and publishes nothing. Audit and event `fleet.zone_set_published`, the audit row with `added`, `name`,
`main` and `draft_id`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`,
`zone_invalid`, `zone_name_taken` (`RD409`: another zone of the published set or the open draft keeps the name; an
automatic zone centred inside the area gives its name up), `zone_set_too_large`, `main_zone_required`.

### `fleet.zone_names_set(p_actor uuid, p_tenant uuid, p_zone uuid, p_name text, p_aliases text[]) returns fleet.zone_t`
Member with `zones_edit`. Changes what one published place is called, live at once as the next version, without the
draft. `p_name` is the name every screen, trip and alert shows; `p_aliases` is all its other names, at most 10, which
replace those it has (one equal to the name is dropped). The point, radius, main flag and kind stay. `p_zone` may be of
an older version: the zone that stands for it now is changed, unless its names are no longer those of `p_zone`
(`RD409 zone_names_changed`). The same names again return the zone and publish nothing. An automatic zone is kept as
edited by the owner; an open draft's copy takes the names unless the draft renamed it. Learned routes are carried over.
Trips already closed keep the name they were recorded with, and the usual time of a route starts again under its new
name, until the trips are rebuilt. Audit and event `fleet.zone_set_published`, the audit row with `renamed`, `from`,
`name`, `aliases` and `draft_id`.
Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`,
`name_invalid`, `aliases_invalid`, `zone_not_found`, `zone_names_changed`, `zone_name_taken`, `zone_set_too_large`,
`main_zone_required`.

### `fleet.zone_set_current(p_actor uuid, p_tenant uuid, p_include_draft boolean default false) returns fleet.zone_set_t`
Member with `fleet_view`. The published set with the highest version, or the draft when asked for it.

### `fleet.zones_list(p_actor uuid, p_tenant uuid, p_zone_set uuid default null) returns setof fleet.zone_t`
Member with `fleet_view`. `p_zone_set` null means the current published set. Main zone first, then name.

### `fleet.zone_routes_list(p_actor uuid, p_tenant uuid, p_zone_set uuid default null) returns table(id uuid, origin_zone uuid, destination_zone uuid, checkpoints jsonb)`
Member with `fleet_view`. The learned routes of a set for a map layer, `p_zone_set` null meaning the current published
set: `zone_routes_json`'s rows, the engine's own view, in its order, with `checkpoints` `[{"lat","lon"}]` in driving
order (`[]` when none). Both ends are main zones of the same set, so read the set once (`zone_set_current`) and pass
its id here and to `zones_list` to draw zones and routes from one version. A set of another tenant lists nothing.

### `fleet.latest_positions(p_actor uuid, p_tenant uuid) returns setof fleet.vehicle_position_t`
Member with `fleet_view`. One row per `active` vehicle of the tenant, with the latest position of the device
currently linked to it, or null position columns when the vehicle has no device or the device has never
reported. A scoped member sees only their plates. This is the live map: it reads `telemetry.latest` through the
vehicle's open device link, so a device moved between vehicles yesterday does not move yesterday's history.

Four fields are computed here rather than in each client, so the web and the phone draw the same picture:
`online` is the listener's view of the TCP session, from the device row; `stale` is silence longer than twice the
model's stop period (Teltonika parameter 1000, so a 300 s profile goes stale at 600 s) and never under a minute;
`moving` reads the movement input `io."240"` when the device sends one and otherwise falls back to `speed >= 5`,
and is never true for a stale position, so parked GPS jitter of 1 to 3 km/h cannot make a marker flicker;
`quarantined` marks a device that failed SIM attestation, so a client never draws its position as truth.
`zone_name` is the published zone the vehicle sits in, or null, so a list can say "at Kencom" without a call per
vehicle.

### `fleet.vehicle_statuses(p_actor uuid, p_tenant uuid) returns table(...latest_positions' columns..., since timestamptz, place_name text)`
Member with `fleet_view`. The owner app's fleet list: `latest_positions`' rows, columns, order and scope, so the list
and the map never disagree, plus two columns. `since` is when the vehicle entered its current state: for a stale fix
the time of that fix (offline since); otherwise the first fix after the newest fix in the opposite moving state,
looking back at most 24 hours and never before the device was linked to the vehicle, or the oldest fix of that
window when every fix shares the state. The per-fix moving rule is `latest_positions`' own. `place_name` is
`zone_name`, else the name of a learned place that is not dismissed and whose grid cell holds the point (most visited
first), else null. Both are null when the vehicle never reported, and both are null for a quarantined fix, so a client
neither dates nor names a position it may not draw. Raises what `latest_positions` raises (RD403).

## Role `rada_worker`: fleet

### `fleet.vehicle_for_imei(p_imei text, p_at timestamptz default null) returns table(vehicle_id uuid, tenant_id uuid, plate text)`
The vehicle a device was linked to at that instant (default `now()`), for the trip engine. Zero rows when the
device was not linked then. This is why the link is effective-dated: a replayed packet from last week must land
on the vehicle that carried the device last week.

### `fleet.vehicle_by_payment_target(p_shortcode text, p_account_ref text, p_at timestamptz default null) returns table(vehicle_id uuid, tenant_id uuid, plate text)`
The vehicle whose payment target matched that shortcode at that instant, for matching payments. A till matches
on the shortcode alone with `p_account_ref` null; a paybill matches on both, comparing the account reference
case-insensitively after trimming. Zero rows when nothing matched, which is how a payment becomes `unmatched`
rather than an error.

### `fleet.zone_set_for_engine(p_tenant uuid) returns table(zone_set_id uuid, version integer, zones jsonb, routes jsonb)`
The published zone set of a tenant as one row, with `zones` a JSON array of
`{"id", "name", "lat", "lon", "radius_m", "main", "kind"}`, so the engine reads a tenant's geometry in one call.
`kind` (0062) is `terminus`, `stage`, `night`, `garage`, `car_wash` or `fuel`; the engine ends a run that enters a
service place as that kind of noise. Zero rows when the tenant has never published. `routes` (0059) is the set's learned routes,
`[{"id", "origin", "destination", "confidence", "checkpoints": [{"lat", "lon"}]}]`, where origin and destination
are ids of the set's main zones; `[]` when nothing was learned.

### Which engine builds a tenant's trips (0062)

`trips.engine_version_for(p_tenant uuid) returns integer`, granted to `rada_worker`: 2 or 3, never null. A tenant
with no row in `trips.tenant_engine`, and an unknown tenant, answers 2, so the table starting empty keeps version 3
off after a deploy. Raises nothing.

`trips.engine_version_set(p_actor uuid, p_tenant uuid, p_version integer) returns integer`, granted to `rada_api`,
called by `radactl trips engine`: moves one tenant and returns the version now in force. It needs staff permission
`engine_thresholds` (RD403), is audited, applies from the worker's next pass and rebuilds nothing. RD400
`engine_version_invalid`, RD404 `tenant_not_found`.

### Which rules build a tenant's trips from which day (0092)

A reviewed proposal goes live for one tenant from the start of an operating day (00:00 UTC, 03:00 in Nairobi). The
history in `trips.rules_adoptions` is append-only: the row with the latest `live_from` at or before a time is in force
then, and of two rows for the same day the later one. A row with no proposal returns the tenant to the rules in force.
No row is written by a deploy, so nothing changes until staff act.

- `trips.rules_adopt(p_actor uuid, p_tenant uuid, p_proposal integer, p_live_from timestamptz) returns
  trips.rules_adoptions`, granted to `rada_api`, called by `radactl trips go-live`. Staff permission
  `engine_thresholds` (RD403); audited as `trips.rules_adopt`. `p_proposal` null switches the proposal off. RD404
  `tenant_not_found`, `rules_proposal_unknown`; RD400 `rules_live_from_invalid` (null, already begun, or not 00:00
  UTC); RD409 `rules_engine_mismatch` (the proposal's engine is not the tenant's, so this never changes the engine).
- `trips.rules_adopt_back(p_actor uuid, p_tenant uuid, p_proposal integer, p_live_from timestamptz) returns
  table(id bigint, tenant_id uuid, proposal_version integer, live_from timestamptz, set_by uuid, set_at timestamptz,
  queued integer)`, granted to `rada_api`, called by `radactl trips go-live --rebuild`: the same change from an
  operating day that has begun (today's or one of the 89 before it), and in the same transaction every day since of
  each of the tenant's vehicles queued for the re-run (`trips.rerun_enqueue_days` for that tenant), so the trips
  already built are rebuilt by it; `queued` is the vehicle-days queued or bumped. A later row still wins from its own
  day. Same permission and refusals as `trips.rules_adopt`, except RD400 `rules_live_from_invalid` is a day to come
  or more than 89 days before today's; audited as `trips.rules_adopt_back` with the days and the rows.
- `trips.rules_adoptions_for(p_actor uuid, p_tenant uuid) returns setof trips.rules_adoptions`, granted to
  `rada_api`: the tenant's history, the latest `live_from` first, at most 100. Same permission.
- `trips.rules_in_force_for(p_tenant uuid, p_at timestamptz) returns table(proposal_version integer, engine_version
  integer, overrides jsonb, live_from timestamptz, termini jsonb)`, granted to `rada_worker`: one row while a proposal
  builds the tenant's trips at `p_at`, none while the rules in force do. `termini` is the proposal's
  `trips.rules_proposal_termini` rows for the tenant as a JSON array by name, so the runner waits on one read. The runner asks at the start of the operating day of
  each batch's positions and a re-run at the start of the day it rebuilds, so a day is built and rebuilt by the same
  rules. The engine is then
  `Proposal.engine` over the active thresholds, with those termini added to the zone set, exactly what the rules preview replays.

Since 0092 an engine 3 trip may also be `done` with `close_reason` `returned_to_origin` and no reasons (proposal 3's
long return). Engine 2 keeps its rule that a Completed trip arrived; `trips.trip_reasons` and the table agree.

### Runs that are not trips, and who sees them (0062)

Noise runs (`loop`, `garage`, `car_wash`, `fuel`, and since 0080 `positioning`) are never trips and are never paid,
judged or learned from. They are recorded in `trips.excursions` and hidden by default. Visibility resolves owner, then fleet, then platform, then
hidden, in `trips.noise_shown` alone, and is display only. All granted to `rada_api`; `p_changes` is one or more
kinds as `{"<kind>": <boolean>}`, and null clears a layer where a layer can be cleared.

- `trips.noise_visibility_get(p_actor, p_tenant) returns table(kind text, shown boolean, source text)`: what a
  member sees. `source` is owner, fleet, platform or seed, and never reaches a response.
- `trips.noise_visibility_set(p_actor, p_tenant, p_changes jsonb) returns integer`: the owner's layer.
- `trips.noise_visibility_detail(p_actor, p_tenant default null) returns table(kind text, platform_shown boolean,
  fleet_shown boolean, owner_shown boolean, shown boolean)`: every layer, for the office.
- `trips.noise_visibility_platform_set(p_actor, p_changes jsonb) returns integer` and
  `trips.noise_visibility_fleet_set(p_actor, p_tenant, p_changes jsonb) returns integer`: staff writes.
- `trips.noise_runs_for_day(p_actor, p_tenant, p_vehicle, p_day date) returns table(kind text, zone text, exited_at
  timestamptz, returned_at timestamptz, distance_m integer, loops integer)`: one vehicle's shown runs that day, newest
  first, at most 500. RD404
  `vehicle_not_found` for a vehicle that is missing, in another fleet or outside the actor's scope, all alike.
- `trips.route_norms_for(p_actor uuid, p_tenant uuid, p_route_key text default null) returns table(route_key text,
  band_start_hour smallint, band_end_hour smallint, trips integer, duration_p25_s integer, duration_p50_s integer,
  duration_p75_s integer, distance_p25_m integer, distance_p50_m integer, distance_p75_m integer, distance_source
  text, computed_at timestamptz)` (0063): a fleet's usual trip per route and time-of-day band, for the owner's trip
  screens. Member with `fleet_view`; a member with a `vehicle_scope` gets no rows, since a norm is built from every
  vehicle's trips and a band one vehicle drove alone is that vehicle's times. One route (`p_route_key`) or every route (null), ordered by `route_key` and `band_start_hour`; only
  bands with at least the active `norm_min_trips` trips. `band_end_hour` is the next start hour in the active
  `norm_band_hours`, wrapping past midnight to the first, and equals the start when there is one band; a stored band
  that is no longer a start hour (the hours changed and the worker has not run since) ends at the next active start
  after it. The 25th, 50th and 75th percentile duration (seconds) and distance (metres), `distance_source`
  `odometer` or `gps`, and `computed_at`, when the worker worked them out. No rows means no usual trip yet, and the
  screen hides the line. `RD403` from `tenancy.assert_member`; `RD400 route_key_invalid` (not 1 to 60 lowercase
  letters, digits and hyphens).

### Roles `rada_api` and `rada_worker`: geocoder place cache (adapters' `PgPlaceStore`)

One global table, `fleet.place_cache`, with no tenant column: a provider's name for a cell is the same for every
tenant. Learned places (tenant data) are a separate table that joins it on the cell. The caller computes the cell
(`round(deg * 1e6) // size`, micro-degrees); SQL never recomputes it. The key is provider plus cell, size included.

### `fleet.place_cache_get(p_provider text, p_cell_size integer, p_cell_lat integer, p_cell_lon integer) returns table(name text, kind text, source text)`
Both roles. Zero rows on a miss or an expired row (an expired row is never served, pruned or not). `name = ''` is
a cached "no name here", and a cell staff blocked reads the same way. Never raises.

### `fleet.place_cache_put(p_provider text, p_cell_size integer, p_cell_lat integer, p_cell_lon integer, p_lat double precision, p_lon double precision, p_name text, p_kind text, p_source text, p_ttl_seconds integer) returns void`
Both roles. Upsert on the key, last write wins, `expires_at = now() + ttl`, except over a block that has not
expired, which the put leaves alone. `RD400 place_invalid` for anything outside the grammar (errors.md). The name
rule is a floor under the adapters' `clean_name`; a phone number in a name is refused again at the notification
(`alerts.phone_shaped`).

### `fleet.job_prune_place_cache(p_limit integer default 10000) returns integer`
Worker. Deletes rows already past `expires_at` (blocks included), oldest first, at most `p_limit` (1..100000,
`RD400 limit_invalid`), and returns how many; repeat while it returns the limit.

### `fleet.place_cache_purge(p_actor uuid, p_provider text, p_cell_size integer, p_cell_lat integer, p_cell_lon integer, p_name_contains text, p_block_days integer, p_apply boolean) returns integer`
API, staff with `platform_settings` (F3). One provider, and either one whole cell (`p_name_contains` null) or a
piece of the name (3..80 characters, plain text, case-insensitive, the cell null). `p_block_days` 0 deletes the
rows, so the provider is asked again on the next miss; 1..365 blanks each name and blocks puts until then, for a
name the provider still serves. A block by cell holds whether the cell is cached or not: with no row, the
blocked row is inserted (point: the cell's centre, clamped; `source` `purge`), so the block is always one row. A
name match acts only on what is cached. `p_apply` false only counts the rows it would change; true changes them and audits
`fleet.place_cache_purged` with the selector and the count. Returns the rows matched. `RD403` from
`identity.assert_staff`, `RD400 purge_invalid` (also a cell outside the cache's ranges). Runbook:
`docs/runbooks/db-place-cache.md`.

## Learned places (fleet; migration 0033, 2026-10-26)

Matatus turn and wait at places nobody drew as a zone. The engine already reports them: a `trips.trip_closed` with
reason `turned_back` ends at the far point, and one with `long_stop` ends where the vehicle stood. Counting those
points per tenant, on the geocoder's grid, gives the owner a list to name, dismiss or promote to a zone. The cell is
computed in Python (`rada.adapters.geocoder.port.Cell`, micro-degrees floor-divided by the size) and stored as
given; the database checks it against the point but never recomputes it. A learned place therefore meets the
global `fleet.place_cache` on `(cell_size, cell_lat, cell_lon)` for its default name, and never shares a row with it.

Tables, under forced RLS like every tenant table:
- `fleet.learned_places(id, tenant_id, cell_size, cell_lat, cell_lon, kind, name, name_source, lat, lon, visits,
  first_seen, last_seen, status, zone_id)`, unique on `(tenant_id, cell_size, cell_lat, cell_lon, kind)`. `kind` is
  `turn` or `stop`, `name_source` is `geocoder` or `owner` (both or neither with the name), `status` is
  `candidate`, `dismissed` or `promoted`. `lat` and `lon` are the running mean of the observed points, and `visits`
  is a lifetime total. `zone_id` is the zone a promotion added; deleting that zone from the draft clears it.
- `fleet.learned_place_visits(trip_id primary key, tenant_id, place_id, vehicle_id, at, lat, lon)`, one row per
  observed trip, so a redelivered event never counts twice.

Visible to unscoped members only, like an alert with no vehicle: a place learned from vehicles outside a member's
scope would tell that member where those vehicles go.

### `fleet.learned_place_observe(p_tenant uuid, p_vehicle uuid, p_trip uuid, p_kind text, p_cell_size integer, p_cell_lat integer, p_cell_lon integer, p_lat double precision, p_lon double precision, p_at timestamptz, p_name text default null) returns table(place_id uuid, is_new boolean, visits integer)`
`rada_worker`, machine path, no actor. The worker calls it for a `trips.trip_closed` with reason `turned_back`
(kind `turn`) or `long_stop` (kind `stop`) and a non-null `end`; `p_name` is the geocoder's name for the cell.
- **Idempotent on `p_trip`.** A second call for the same trip changes nothing and returns that place with
  `is_new = false` and its current `visits`. Two concurrent deliveries take turns on the visit's key.
- **A new place** is a `candidate` with one visit, named `p_name` with `name_source = 'geocoder'`, or unnamed.
- **A known place** gains a visit and moves its mean point, `first_seen` and `last_seen`. It keeps its status (a
  dismissed or promoted place still counts) and its name: a geocoder name only fills a place that has none, and an
  owner's name is never replaced.

Errors in order:
- `RD400 kind_invalid`: not `turn` or `stop`;
- `RD400 cell_invalid`: a size outside 1..1000000, or indices of no point on earth at that size;
- `RD400 point_invalid`: a point off the earth (NaN included), outside its cell by more than a micro-degree (the
  slack keeps Python's rounding and SQL's from disagreeing on a boundary), or `p_at` more than 5 minutes ahead of
  the database's clock;
- `RD400 name_invalid`: `p_name` over 80 characters, or with a control, line-break or bidi character or a phone
  number (the rule of alert text);
- `RD404 trip_not_found`: the trip is not the tenant's and the vehicle's, is live, or did not close with the kind's
  reason. So a consumer's wrong mapping cannot count an arrival as a place.

### `fleet.job_prune_learned_visits(p_keep interval default '180 days', p_limit integer default 10000) returns integer`
`rada_worker`, daily. Deletes at most `p_limit` (1..100000, `RD400 limit_invalid`) visit rows older than `p_keep`
(at least 30 days, `RD400 window_invalid`), oldest first, and returns the count; the worker repeats it while the
count equals the limit. `visits` on the place is a lifetime total and is not reduced. A pruned trip is not observed
again, because its events are long gone by then.

### `fleet.learned_places_list(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}') returns setof fleet.learned_place_t`
`rada_api`. Member with `fleet_view`; a scoped member gets no rows rather than an error, because this is a list.
The package must have `learned_places` (`RD403 feature_off`, after the membership), here and in rename, dismiss
and promote; observation is recorded for every tenant, so an upgrade shows its places at once.
Filter keys: `status` (default `candidate`), `kind`, `min_visits` (a JSON number 1..999999, default 3) and `limit`
(a JSON number 1..500, default 100). Anything else, or a value of the wrong JSON type, is `RD400 filter_invalid`.
Ordered by `visits` descending, then `last_seen` descending; the page is cut on the index before `visits_7d` and
`inside_zone` are computed for each row.

### `fleet.learned_place_rename(p_actor uuid, p_tenant uuid, p_place uuid, p_name text) returns fleet.learned_place_t`
`rada_api`. Member with `zones_edit` and no vehicle scope. Sets the trimmed name and `name_source = 'owner'`.
Audited (`fleet.learned_place_renamed`, old and new names); renaming to the current name changes nothing and is not
audited. Errors: `RD403` from `tenancy.assert_member`; `RD404 place_not_found` (another tenant's place, no place,
or a scoped actor, all the same answer); `RD400 name_invalid` (blank, or the name rule above).

### `fleet.learned_place_dismiss(p_actor uuid, p_tenant uuid, p_place uuid) returns fleet.learned_place_t`
`rada_api`. Member with `zones_edit` and no vehicle scope. Sets `dismissed`: not listed by default, still counting.
Repeating it changes nothing and is not audited again (`fleet.learned_place_dismissed`). A promoted place whose
zone exists is `RD409 place_promoted`; one whose zone was deleted from the draft may be dismissed. Errors also
`RD403` and `RD404 place_not_found` as for rename.

### `fleet.learned_place_promote(p_actor uuid, p_tenant uuid, p_place uuid, p_radius_m integer default 100) returns fleet.zone_t`
`rada_api`. Member with `zones_edit` and no vehicle scope. Adds a zone named after the place, at its mean point, to
the tenant's draft zone set by calling `fleet.zone_upsert` itself, so every zone rule and its audit apply once (a
zone name is at most 60 characters, so a longer place name is `RD400 zone_invalid`; the radius range; the set cap
`RD409 zone_set_too_large`). Marks the place `promoted` with the zone's id, audits `fleet.learned_place_promoted`
and returns the zone. It does not publish. A promoted place whose zone exists returns that zone and changes
nothing; one whose zone was deleted gets a new zone. Errors in order: `RD403`, `RD404 place_not_found`,
`RD400 name_invalid` (an unnamed place: name it first), then those of `zone_upsert`.

## Role `rada_api`: install

An install moves a device from Rada's inventory onto a customer's vehicle, in the field, on a phone, often with
one bar of signal. The shape of this module follows from that: a job is a small state machine
(`scheduled` to `checks_running` to `live`, or `returned`), every step is its own idempotent call so a lost
response can be retried, and the step that matters (`job_activate`) is one transaction that either links the
device and goes live or changes nothing.

A technician is an `identity.users` row of kind `technician` with an `install.technicians` row holding their
employer and the fleets they may work on. A technician sees only their own jobs (`jobs_mine`) and may act only
on those (`jobs_execute`); they are never a member of the tenant, so none of these procedures takes a tenant
from the caller: it comes from the job.

Request status is `new`, `scheduled`, `done` or `cancelled`; job status is `scheduled`, `checks_running`, `live`,
`returned` or `cancelled`.

The four safety checks (`power`, `ignition`, `gps`, `sim`) are measured from telemetry, so each has a window on
the database's clock (`job_check_begin`), and a `pass` is stored only when telemetry since the window's start
proves it (`install.check_evidence`, under Internal functions). The API computes the verdict and its time limits
from the two reads below; the database holds the floor, so no code path can assert a pass without data.

### `install.request_create(p_actor uuid, p_tenant uuid, p_plate text, p_contact_phone text, p_notes text) returns install.request_t`
Member with `vehicles_edit`. The customer asks for an install on a plate that may not be a vehicle yet;
`p_plate` is normalised like every plate (`RD400 plate_invalid`), `p_contact_phone` is E.164 `+254`
(`RD400 phone_invalid`), `p_notes` is up to 500 characters. When the plate already names a vehicle of the
tenant, the request is linked to it. One open request per plate (`RD409 request_open`). Audit
`install.request_created`, event `install.request_created` so staff see it without polling.

### `install.requests_list(p_actor uuid, p_tenant uuid default null, p_filter jsonb default '{}') returns setof install.request_t`
With `p_tenant`: member with `fleet_view` sees that tenant's requests. With `p_tenant = null`: staff with
`customers_view` sees every tenant's. Filter keys `status`, `limit` (1..500, default 100).

### `install.request_cancel(p_actor uuid, p_tenant uuid, p_request uuid) returns boolean`
Member with `vehicles_edit`, or staff with `customers_edit` (pass `p_tenant = null`). `false` when the request
was not open. A request with a job that is past `scheduled` raises `RD409 job_in_progress`. Audit.

### `install.technician_upsert(p_actor uuid, p_user uuid, p_employer text, p_fleets_allowed uuid[], p_active boolean) returns install.technician_t`
Staff with `technicians_edit`. A full replace with no defaults: every argument is stated on every call, so an
employer rename can never widen or reactivate a technician by omission. `p_user` must be an active `technician`
user (`RD404 user_unknown`); `p_employer` is 1 to 60 characters (`RD400 employer_invalid`); `p_fleets_allowed` null
means every tenant, otherwise the tenants this technician may be scheduled on (`RD404 tenant_not_found` for one
that does not exist); an empty list is refused (`RD400 fleets_invalid`), since a technician who may work nowhere
is `p_active = false`; `p_active` null is refused (`RD400 active_invalid`). Audit with the old and new values.

### `install.technicians_list(p_actor uuid, p_active boolean default true) returns setof install.technician_t`
Staff with `technicians_view`. Carries the technician's name, phone, employer, allowed fleets and whether they
have a registered mobile device, because a technician without one cannot run a job.

### `install.job_create(p_actor uuid, p_request uuid, p_technician uuid, p_scheduled_for timestamptz) returns install.job_t`
Staff with `technicians_edit`. The request must be open (`RD404 request_not_found`, `RD409 request_closed`), the
technician must be active with a registered device (`RD409 technician_unavailable`) and allowed on that fleet
(`RD403 fleet_not_allowed`), and `p_scheduled_for` must be within the next 90 days
(`RD400 scheduled_for_invalid`). The job starts `scheduled` and the request becomes `scheduled`. One open job
per request (`RD409 job_open`). Audit `install.job_created`, event `install.job_created` so the technician's
phone can be notified.

### `install.job_cancel(p_actor uuid, p_job uuid, p_reason text) returns boolean`
Staff with `technicians_edit`. Only while `scheduled` (`RD409 job_state`). The request reopens. Audit.

### `install.jobs_list(p_actor uuid, p_filter jsonb default '{}') returns setof install.job_t`
Staff with `technicians_view` sees every job; a technician with `jobs_mine` sees only their own, whatever the
filter says. Filter keys `status`, `technician_id`, `from`, `to`, `q` (up to 16 characters: any part of the plate
or the IMEI, any case, spaces ignored, compared as literal text), `limit` (held to 1..500, default 100), `offset`.
Soonest first, the id settling equal times.

### `install.jobs_count(p_actor uuid, p_filter jsonb default '{}') returns bigint`
How many jobs the same filter reaches; its `limit` and `offset` are checked and then ignored. Access as
`install.jobs_list`, by the same check, so a technician counts only their own.

### `install.job_get(p_actor uuid, p_job uuid) returns install.job_t`
The job's technician, or staff with `technicians_view`. `RD404 job_not_found` for anything else, so a job id
cannot be probed.

### `install.job_scan(p_actor uuid, p_job uuid, p_imei text) returns install.job_t`
The job's technician, with `jobs_execute`. This is the step that goes wrong in the field, so every refusal has
its own code: `RD400 imei_invalid` (not 15 digits), `RD404 device_unknown` (not in Rada's inventory, or held
by another tenant: that unit gets the same code, hint and message before any check of its state, so a scan cannot
probe whether another fleet has an IMEI or whether it is retired, faulty or fitted), `RD409 device_installed`
(already linked to a vehicle), `RD409 device_on_other_job` (scanned on another open job), `RD409 device_faulty`
(quarantined or in status `tamper`), `RD409 device_retired`. A unit in Rada's stock (no tenant) or one the
job's tenant already holds is accepted; a stock unit becomes the tenant's only at `job_activate`. On success the IMEI is recorded on the job, the job
moves to `checks_running`, and scanning the same IMEI again is a no-op that returns the job, because the
technician's phone will retry. Scanning a different IMEI while `checks_running` replaces the first, which is
what happens when the first unit is dead; the recorded checks and their windows go with it. Audit
`install.job_scanned`.
Errors in order: `actor_unknown`, `actor_disabled`, `job_not_found`, `job_state`, `imei_invalid`,
`device_unknown` (another tenant's unit included), `device_retired`, `device_faulty`, `device_installed`,
`device_on_other_job`.

### `install.job_identify(p_actor uuid, p_job uuid) returns bigint`
The job's technician. Queues a `getinfo` on the scanned device and returns the command id, so the technician can
confirm the unit in their hand is the unit that answers. The listener's normal queue carries it; the technician
polls `install.job_identify_get` through the app. The gate of the job's reads: `RD409 job_state`, `job_no_device`
when nothing has been scanned, `device_installed` once the unit is fitted to a vehicle. A repeat returns the
identify the same user left queued, never one another user queued.

### `install.job_identify_get(p_actor uuid, p_job uuid, p_id bigint) returns table(status text, response text, created_at timestamptz, sent_at timestamptz, answered_at timestamptz)`
The job's technician, or staff with `technicians_view`, under the gate of `job_device_status` (`RD409 job_state`,
`job_no_device`, `device_installed`). The reply to the job's identify, which the technician's phone polls with the
id `job_identify` returned: `devices.get_command` admits staff and members only. Only an install `getinfo` on the
job's unit, queued by the job's technician (or by the staff user reading it), is returned; any other id, an owner's
command on the same unit included, is `RD404 command_not_found`. One row: status, the unit's response once it has
answered, and the times.

### `install.job_check_begin(p_actor uuid, p_job uuid, p_kind text, p_restart boolean) returns timestamptz`
The job's technician, while `checks_running` (`RD409 job_state`) and the unit is not yet fitted to a vehicle
(`RD409 device_installed`). Starts the window of `power`, `ignition`, `gps`
or `sim` (`RD400 check_kind_invalid` for any other kind) at the database's `now()` and returns it; the caller
never supplies the time. `p_restart` is required (`RD400 restart_invalid`): `false` returns the stored start when
there is one, because the phone will retry; `true` moves the start to now and drops that kind's recorded check,
which was measured in the old window. A window belongs to the scanned unit, and a rescan of another unit drops
every window. Audit `install.job_check_begun`.

### `install.job_record_check(p_actor uuid, p_job uuid, p_kind text, p_result text, p_value jsonb default '{}') returns install.job_check_t`
The job's technician, while `checks_running`. `p_kind` is one of `power`, `ignition`, `gps`, `sim`, `tamper`,
`mounting` (`RD400 check_kind_invalid`); `p_result` is `pass` or `fail` (`RD400 check_result_invalid`);
`p_value` is a small jsonb object with what was measured. Recording the same kind again replaces it, so a
retried check is not a second row. A `pass` of `power`, `ignition`, `gps` or `sim` needs a window begun for the
job's current unit (`RD409 check_not_begun`) and telemetry since its start that proves it (`RD409
check_unproven`, the message names the reason); a `fail` needs neither. Audit.

### `install.job_photo_record(p_actor uuid, p_job uuid, p_kind text, p_storage_key text, p_sha256 text, p_bytes integer, p_content_type text) returns install.job_photo_t`
The job's technician. Photo **metadata** only: the database never holds an image. `p_kind` is `before`,
`after`, `plate` or `mounting`; `p_storage_key` is the object key the app uploaded to; `p_sha256` is 64 hex
characters; `p_bytes` is 1 to 20000000; `p_content_type` is `image/jpeg` or `image/png`
(`RD400 photo_invalid`). The same `(job, kind)` replaces, and the same `p_sha256` twice for one kind is a no-op,
so a retried upload does not duplicate; the same `p_sha256` under another kind is `RD409 photo_reused`, because
one image cannot be both the before and the after of a mount. Audit.

### `install.job_activate(p_actor uuid, p_job uuid) returns install.job_t`
The job's technician, with `jobs_execute`. **One transaction, all of it or none of it.** In order: the job must
be `checks_running` with a scanned device (`RD409 job_state`, `RD409 job_no_device`); every required check
(`power`, `ignition`, `gps`, `sim`) must have a `pass` (`RD409 checks_incomplete`, whose message names the
missing ones), and telemetry must still prove each (`RD409 checks_unproven`, naming each kind and its reason:
a pass stored before the rule, or a unit quarantined since); a `before` and an `after` photo must exist (`RD409 photos_missing`); the job's vehicle must
exist, which it does because `job_create` required a request with a plate that is now a vehicle
(`RD404 vehicle_not_found`). Then, in the same transaction: a unit still in Rada's stock becomes the job's
tenant's (status `online` when it is connected, else `assigned`; its latest report moves with it, so the owner
sees the vehicle at once; audit `devices.device_allocated` with the job), the device is linked to the vehicle through the
same code path a tenant uses (`fleet.vehicle_link_device`'s internal half, so the one-open-link rules and the
device checks are not duplicated), the device is marked commissioned, the job becomes `live`, the request
becomes `done`, and two events are appended: `install.job_activated` for billing to start the subscription and
`install.owner_notified` for the worker to tell the owner their vehicle is live. Calling it again on a `live`
job returns the job unchanged, because the technician's phone will retry. Audit `install.job_activated`.
Errors in order: `actor_unknown`, `actor_disabled`, `job_not_found`, `job_state`, `job_no_device`,
`checks_incomplete`, `checks_unproven`, `photos_missing`, `vehicle_not_found`, `device_in_use`.

### `install.job_return(p_actor uuid, p_job uuid, p_reason text) returns install.job_t`
The job's technician, or staff with `technicians_edit`. The job becomes `returned` with the reason (1 to 200
characters), the job no longer holds the scanned unit, so another job can scan it (the unit itself is untouched:
a stock unit stays in stock, since only activation allocates it), and the request reopens so it can be
scheduled again. This is the honest end of a visit where the install could not be completed. Audit and event
`install.job_returned`.

### `install.job_checks_list(p_actor uuid, p_job uuid) returns setof install.job_check_t`
### `install.job_photos_list(p_actor uuid, p_job uuid) returns setof install.job_photo_t`
The job's technician, or staff with `technicians_view`. Newest first.

### `install.job_device_status(p_actor uuid, p_job uuid) returns table(imei text, online boolean, last_seen timestamptz, sim_iccid text, attested_iccid text, attested_at timestamptz, quarantined boolean, "time" timestamptz, received_at timestamptz, lat double precision, lon double precision, sats integer, ignition integer, voltage_mv integer, speed integer, power_started_at timestamptz, ignition_started_at timestamptz, gps_started_at timestamptz, sim_started_at timestamptz, at timestamptz)`
The job's technician, or staff with `technicians_view`, only while `checks_running` (`RD409 job_state`), with a
scanned unit (`RD409 job_no_device`) not yet fitted to a vehicle (`RD409 device_installed`). Telemetry's own
reads refuse a technician, who is never a tenant member; this one reads only the job's unit, and nothing once the
visit is over. One row: the device, its latest report, each window's start (null when not begun), and `at`, the
database's `now()`, the clock the windows run on. The latest report is null before the first one, while it is
quarantined, and when it arrived before the reach; its position, `ignition`, `voltage_mv` and `speed` are null too when
it was recorded before the reach. The reach (that of `job_positions`) is the later of 15 minutes ago and the end
of the unit's last vehicle link, so a unit moved from another vehicle never shows where that vehicle was, while
`time` and `received_at` still show a tracker clock that is behind. `ignition` is IO 239, `voltage_mv` IO 66 (external supply), null when absent; `speed` is the GPS speed in km/h.

### `install.job_positions(p_actor uuid, p_job uuid, p_since timestamptz) returns table("time" timestamptz, lat double precision, lon double precision, sats integer, ignition integer, voltage_mv integer, received_at timestamptz, speed integer)`
Same gate as `job_device_status`. Positions of the job's unit after `p_since` (null for the whole reach), at most
15 minutes back in device time and none recorded before the end of the unit's last vehicle link, oldest first by `(time, seq)`, 500 rows a page plus any rows sharing the last
time, so paging on the last `time` never skips a row. Quarantined rows are left out. `received_at` is returned
because a check counts a report from when the server received it. `speed` is the GPS speed in km/h.

## Role `rada_worker`: trips

The trip engine is Python in the worker: it reads positions with `telemetry.positions_since`, folds them into
its own state, and writes the result here. The database owns three things it must not: the durable engine state
per vehicle, the trips themselves, and the guarantee that a batch lands completely or not at all. Everything
else about how a trip is detected lives in the worker and may change without a migration, which is why the
state is `jsonb` and carries its own `engine_version`.

### `trips.engine_state_get(p_vehicle uuid) returns table(state jsonb, cursor_time timestamptz, cursor_seq bigint, engine_version integer, live_trip jsonb)`
The durable state of one vehicle's engine and the cursor it had consumed up to. Zero rows for a vehicle the
engine has never seen, and an empty state with no cursor for one that `engine_attempt_failed` set aside before
its first batch; the worker reads both as "start from the beginning". `live_trip` is the open trip as a
JSON object, or null, so the worker does not need a second call to know what it was in the middle of. Its times
(`started_at`, `ended_at`, `created_at`, `updated_at`) are in the payloads' fixed-width UTC form
(`2026-10-20T05:25:10.000000+00:00`), so they compare as text with `trips.trip_closed`.

### `trips.engine_work_list(p_limit integer default 100) returns table(vehicle_id uuid, tenant_id uuid, imei text, after timestamptz, until timestamptz)`
The trip runner's work: one row per active vehicle of an active tenant with an unquarantined position past its
engine's cursor, for the earliest device link that has one. Read the device's positions with
`telemetry.positions_since(imei, after)` and keep only `time < until` when `until` is set. `after` is exclusive:
the cursor, or the link's start less 1 microsecond when that is later or the engine has never seen the vehicle.
`until` is the link's end, null while it is current, so a device moved to another vehicle never feeds the old one
and a position exactly at `until` belongs to the next vehicle. Once the old link's rows are consumed, the next call
lists the vehicle's next link. Ordered by the engine state's `updated_at`, no state first, so each vehicle is
served in turn and one long backlog cannot starve the rest. The current link of a device whose latest report is
quarantined is not listed until a clean report arrives. Read only, no lock: two workers may list the same
vehicle, and `engine_apply`'s repeat rule keeps that correct. `p_limit` 1..1000, else `RD400 limit_invalid`.

### `trips.engine_attempt_failed(p_vehicle uuid) returns void`
Sends a vehicle whose batch failed for a reason of its own to the back of `engine_work_list`: only the engine
state's `updated_at` moves, so a vehicle that fails every time takes one slot per pass over the fleet instead of
one in every page. State, cursor and engine version are untouched, so the next attempt reads the same positions.
A vehicle the engine has never served gets the row `engine_apply` would create (an empty state, no cursor), which
the engine reads as a fresh start. Not for an outage, which the runner raises so its loop backs off. Unknown
vehicle: `RD404 vehicle_not_found`.

### `trips.engine_apply(p_vehicle uuid, p_state jsonb, p_cursor_time timestamptz, p_cursor_seq bigint, p_engine_version integer, p_trips jsonb, p_events jsonb default '[]', p_excursions jsonb default '[]') returns table(trips_written integer, events_written integer, cursor_time timestamptz)`
**One transaction per batch.** The worker passes the state it ended the batch with, the cursor it consumed to,
and the trips it touched. Either all of it lands or none of it does, so a worker that dies mid-batch re-reads
the same cursor and recomputes the same trips rather than leaving a half-written one.

`p_trips` is a JSON array; each element is one trip the batch created or changed:

```json
{"started_at": "2026-10-17T06:12:03.000000+00:00", "ended_at": "2026-10-17T06:48:11.000000+00:00",
 "status": "done", "reason": "arrived", "start_zone": "Githurai Stage", "end_zone": "Kencom",
 "via": ["Githurai Stage", "Thika Road", "Kencom"], "far_point": {"lat": -1.28, "lon": 36.82, "m": 14200},
 "distance_m": 18400, "duration_s": 2168, "max_speed": 74, "stops": 3,
 "route_key": "githurai--kencom", "zone_set_version": 2}
```

`started_at` identifies the trip for this vehicle: a trip is upserted on `(vehicle_id, started_at)`, so a
recomputed batch updates the trip it wrote before instead of adding a second one. `status` is `live`, `done` or
`short`. A trip that was `live` and arrives `done` is closed; a trip that arrives `live` again keeps its id.

**Optional details (0055), the same in `trips.history_apply` and `trips.rerun_apply`:** `threshold_version` (a
stored `trips.engine_thresholds` version), `departure_odometer_m` and `arrival_odometer_m` (the device odometer,
0..4294967295 m; arrival may read below departure after a swap or reset), `km_source` (`can` or `gps`),
`checkpoints_passed` and `checkpoints_total` (both or neither, 0 <= passed <= total <= 1000), and `events`: at most
100 objects `{"type": "departed" | "checkpoint" | "arrived" | "closed", "at": <inside the trip>, "zone": <name or
null>}`, kept in `trips.trip_events` in array order. An absent or null key clears its column, and a trip's events are
replaced whole on every write, so a re-sent or rebuilt trip never doubles them. Any of these malformed is RD400
`trips_invalid`. The keys are read by `trips.trip_details_apply` (not granted), which every writer calls.

**Checkpoints (0061), the same in all three writers:** `checkpoints`, the learned route a judged trip was judged
against, for its map: 2 to 8 objects in driving order, each with exactly the keys `{"lat": <number, -90..90>, "lon":
<number, -180..180>, "passed_at": <time inside the trip> | null, "counted": <boolean, true only with passed_at>}`. Send
it only with `checkpoints_total` equal to its length and `checkpoints_passed` equal to the number counted. It is kept
in `trips.trip_checkpoints` (`idx` 1..8 is the array position, the tenant is the trip's), replaced whole on every
write. Absent or null clears the trip's rows, so a trip that is no longer judged loses them, and the counts may still
come without it. Each JSON type is checked before any cast: a string where a number or boolean belongs, an unknown or
missing key, an off-map position, a `passed_at` outside the trip (`infinity` included, even on a live trip), a counted
checkpoint not passed, or counts that disagree are RD400 `trips_invalid`.

**Excursions (0056), the same in `trips.history_apply` and `trips.rerun_apply`:** `p_excursions` is an array of at
most 100 objects (500 for the other two) `{"zone": <the terminus left, 1..60 characters>, "exited_at": <time>,
"returned_at": <time after exited_at, or null for one that never came back>, "distance_m": <whole metres, 0 or
more>, "kind": <loop, garage, car_wash, fuel or positioning; absent means loop>, "loops": <1..500; absent means
1>}`: a vehicle that left a terminus and came back, or was lost, before it confirmed a trip. A `positioning` run
(0080) left a terminus and parked within `park_radius_m` of it; its `returned_at` is when it parked. Kept in
`trips.excursions`, upserted on `(vehicle_id, exited_at)`, so a re-sent batch rewrites the same ones; one call may not
name one exit time twice. Malformed is RD400 `excursions_invalid`. Version 1 sends none; the default `[]` keeps
callers that do not pass it working. The keys are read by `trips.excursions_apply` (not granted), which every writer
calls.

**The batch is the engine's whole view of the open trip**: every batch names the trip the engine holds open, as
`live`, or as closed when this batch closes it. A stored live trip that the batch does not name is closed by the
database before the batch's trips are written, exactly as the stale job closes one (`short`, `reason: stale`,
`stale_close = true`, ended at `started_at + duration_s`, the last thing known about it, with `end: null`), and
its `trips.trip_closed` is counted in `events_written`. An engine that starts from scratch (an unknown state
schema, a lost state) therefore recovers on its next batch instead of being refused for ever. Recovery is not
silent: the stale close is on the outbox and the trip shows as a stale close.

A trip the engine closed is never reopened: a `live` element naming it is ignored (not counted in
`trips_written`). A trip that only the stale job closed may be resumed: when late records reach the engine (a
data bundle ran out and the backlog arrives), the engine's `live` or closed element replaces the stale close and
clears `stale_close`, because the records are measurements and the stale close was a guess made in silence.
A closed trip (`done` or `short`) carries `reason`, stored as `close_reason`; a live trip carries none. The reasons
depend on `p_engine_version`: version 1 (visit/confirm) closes with `arrived`, `short_turn`, `turned_back`,
`long_stop` or `gap`; version 2 (the state machine) with `arrived`, `returned_to_origin`, `off_route_end`, `timeout`
or `gap`; version 3 (the state machine with noise runs) closes for version 2's reasons and takes every version 2
rule below. Any other version is refused. `stale` is reserved for `job_close_stale_trips`. A version 2 `short`
(Partial) trip also carries `reasons`, an array of distinct lowercase strings stored as `trips.reasons`: every check
it failed, from `low_checkpoints`, `missing_last_checkpoint`, `too_short`, `too_long`, `km_out_of_range`,
`returned_to_origin`, `off_route_end`, `timeout` and `gap`. A version 2 `done` (Completed) trip arrived and has no
reasons; a `short` one that arrived names at least one failed check, and one that did not arrive names its close
among its reasons. Version 1 trips, `done` trips and live trips have none (`reasons` absent or `[]`). Anything else
is `RD400 trips_invalid`, raised by the internal `trips.trip_reasons`, which `history_apply` and `rerun_apply` call
too, so the three writers accept the same closes; migrations 0053 and 0064 hold the same rules as table checks.
`route_key` is the worker's own name for the pair of ends, up to 60 characters of `[a-z0-9-]` with `--` between
the ends (`githurai--kencom`, `githurai--live`), and is what expected takings are keyed by. `zone_set_version` is the published geometry the trip was computed under
(`fleet.zone_set_for_engine`), so a trip stays explainable after the stage moves.

`p_events` is a JSON array of `{"type": "...", "at": "...", "payload": {...}}` the engine wants on the outbox,
appended with the trips in the same transaction, each payload gaining `tenant_id`, `vehicle_id` and `at`. The
engine's vocabulary is one type, `trips.trip_closed`, with payload `{started_at, ended_at, status, reason,
start_zone, end_zone, route_key, distance_m, end: {lat, lon}}` (a long stop is `reason: long_stop`, not a type of
its own). For that type the procedure finds the closed trip of this vehicle whose `started_at` equals
`payload.started_at` and adds its `trip_id`, so every consumer reads one shape whoever closed the trip; an event
that names no closed trip of the vehicle refuses the batch (`RD400 events_invalid`), because it is an engine bug;
so does one naming the live trip this batch superseded, which the engine did not close. A close is announced
once: `trips.trip_closed` is appended only for a trip this batch moved from absent, `live` or stale-closed to
closed. A close already announced (a retried batch, or two workers' overlapping batches) is written again but
not announced again. A resumed trip's close follows the stale one as a correction for the same `trip_id`, so a
consumer keys on `trip_id` and the last close wins.

Rules, in order: the vehicle must exist (`RD404 vehicle_not_found`); `p_state` must be an object under 64 KiB
(`RD400 state_invalid`); `p_cursor_time` must not move backwards (`RD409 cursor_backwards`), because a batch
that re-reads older positions must not retreat the cursor it has already acknowledged; `p_trips` must be an
array of at most 500 well-typed objects (`RD400 trips_invalid`), each with `started_at`, `status` and
`route_key`, `ended_at` set unless `status = 'live'`, and `ended_at > started_at`
(`RD400 trip_times_invalid`); `p_events` at most 100 elements; at most one live trip per batch
(`RD409 live_trip_conflict`). The cursor is the pair `(p_cursor_time, p_cursor_seq)`: a lower sequence at the
same time is backwards too. A batch at exactly the stored cursor is a repeat (a retry after an ambiguous
failure, or a second worker with the same batch): it changes nothing and returns `0, 0` and the cursor.
Errors in order: `vehicle_not_found`, `state_invalid`, `cursor_backwards`, `trips_invalid`,
`trip_times_invalid`, `live_trip_conflict`, `events_invalid`. The km of the positions between the stored cursor
and the new one are added to `trips.odometer_days` (IO 16) in the same transaction, under the same lock, so they
are never counted twice. An increase faster than 150 km/h, over its gap or over 5 seconds if that is longer, adds
nothing and counts as an anomaly.

### `trips.odometer_refill(p_from date, p_to date, p_write boolean default false) returns table(vehicle_id uuid, day date, was_m bigint, now_m bigint)`
For an operator, as the owner; granted to no role. Counts the km of past operating days again from the stored
readings, for days from before the odometer was counted or counted in part, and returns the vehicle-days whose km
differ (`was_m` null where the day had no row). It writes them to `trips.odometer_days` only when `p_write`. A day
the trip engine has not read past, and a day without readings, are left alone. `RD400 range_invalid` for days out
of order or more than 92 of them.

### `trips.job_refresh_expected_takings(p_days integer default 28, p_min_n integer default 5, p_limit integer default 10000) returns table(cells integer, stamped integer)`
Recomputes `trips.expected_takings` from the payments matched to completed trips over the last `p_days`
(1..365), per tenant, route and three-hour band of the operating day. Only paid runs count:
`trips.is_paid_run(close_reason)`, true for `arrived`, `short_turn` and `returned_to_origin` (internal, also used by
`payments.hesabu` and the payment alerts, so the three cannot drift); never any other close and never a live trip.
A version 2 arrival is paid whether it was Completed or Partial. A cell needs at least `p_min_n` trips
before it is published, because a median of two is a rumour. Idempotent: it replaces the whole table for the
window rather than accumulating. `cells` is the number of cells written; `stamped` is how many trips of the window
got their cell's median as `expected_cents`, at most `p_limit` (1..100000, `RD400 limit_invalid`), so repeat while
`stamped` equals the limit. Each call recomputes the cells, and a stamped trip is not picked again, so the repeats
converge. A stamped closed trip moves its `trips.vehicle_days` row, so the call first waits for
`payments.job_process_inbox`'s placing lock and holds it to commit; the worker passes a `p_limit` of at most
1,000, so each hold is short.

### `trips.job_close_stale_trips(p_older_than interval default '6 hours') returns integer`
Closes trips still `live` whose last position is older than the interval, as `short`, with
`stale_close = true` and `close_reason = 'stale'`; a route key ending in `-live` ends in `-stale` instead. A
tracker that loses power mid-trip would otherwise leave a trip open for ever and the vehicle permanently "on a
trip". Returns the number closed. Appends `trips.trip_closed` for each in the engine's payload shape, with
`reason: stale`, `end_zone: null`, `end` from the device's last position (null when there is none), `trip_id`, and
times in the engine's fixed-width UTC form (`2026-10-17T06:12:03.000000+00:00`). A trip that `engine_apply` is
writing at that moment is skipped, not waited for. The engine may later resume and close a stale-closed trip
(see `engine_apply`); consumers key on `trip_id`. It waits for the placing lock and holds it to commit, as the
stamp does.
Since 0078, a trip whose engine state holds an arrival waiting on its stay (`arrive_min_stay_s`) is not stale: it
entered a terminus and fell silent there, as a tracker that sleeps on parking does, so it is closed as that arrival.
The state's `pending.closed` is the engine's own close of it, `{trip, event}` in `engine_apply`'s trip and
`trips.trip_closed` shapes, ended at the zone entry with the trip's distance, stops and top speed then; the job writes
it through `engine_apply` with the stored state and no cursor, so the trip (`done` or `short`, reason `arrived`,
`returned_to_origin` or `off_route_end`, `stale_close` false), its details and its one `trips.trip_closed` are exactly
what the engine writes. When the tracker reports again the engine confirms the same arrival, which rewrites the trip
unchanged and announces nothing twice. A vehicle whose engine state is being written is skipped like its trip. A
pending close `engine_apply` refuses is logged as a warning and the trip is closed stale as before. Under engine 3 a
pending return to the origin inside the loop radius has no close (it is a noise run) and is closed stale as before.

### `trips.job_engine_behind(p_behind_for interval default '30 minutes', p_limit integer default 100) returns table(raised integer, behind integer, cleared integer)`
Tells staff when a vehicle's trip engine has fallen behind its positions, so a stall (a batch the database keeps
refusing, a worker loop that skips a vehicle) is seen within the hour instead of days later. `rada_worker`, every
few minutes; lifts RLS like the other jobs. A vehicle is behind when it is `active`, its tenant is `active`, it has
a `trips.engine_states` row, and the first unquarantined position the engine has still to consume was **received**
(`received_at`) more than `p_behind_for` ago. Those are the positions `engine_work_list` hands the engine: on the
earliest device link holding one after the cursor (or the link's start), never on the current link of a device whose
latest report is quarantined, which the engine waits on by design. Received time, not fix time, so a tracker's old
buffer uploaded now is fresh work, not an alarm. A vehicle the engine has never served has no row and is left out.

One alert per stall: `behind_alerted_at` is set only where it was null, in the statement that decides to raise, so
two runs cannot both raise for one stall; a vehicle no longer behind has it cleared, so its next stall raises again.
`updated_at` is never touched, so the work list's order stays the engine's. Each alert is
`core.security_alert('trip_engine_behind', 'high', 'Trip engine behind on <plate>', payload)`, so the worker texts
the active supers and the audit holds `security.alert`; the payload is `{vehicle_id, tenant_id, plate, cursor_at,
waiting_since, engine_version}` and never a position. Oldest wait first, at most `p_limit` alerts per call, so repeat
while `raised` equals the limit. Returns `raised` (new alerts), `behind` (vehicles behind now, alerted before or
not) and `cleared` (vehicles whose engine caught up since their alert). `p_behind_for` 10 minutes..24 hours, else
`RD400 window_invalid`; `p_limit` 1..1000, else `RD400 limit_invalid`. One probe per link on the `(imei, time)`
prefix of `positions_dedupe`, so the cost follows the fleet.

### Late records: the re-run (0051)
The live engine reads only after its cursor, so a position stored at or before it (a tracker flushing its buffer
after a dead spell) is never read. `telemetry.ingest_batch` queues that vehicle's operating day on
`trips.rerun_queue` (rule 9), and the worker rebuilds a window around the late record with these four, all
`rada_worker`, each lifting RLS. The window runs from a quiet point before the late record to one the live engine
has passed, so the replay never touches the live engine's trip, state, cursor, events or odometer. Flow:
`rerun_work_list`, then per row `rerun_window`, `rerun_positions` until empty, the engine replayed over them, and
`rerun_apply`. On `rerun_none`, `rerun_not_ready`, `rerun_stale` or `engine_moved`, drop the row and list again:
the queue row is still there unless another apply took it. On any other failure of the row's own (never an outage),
call `rerun_attempt_failed`, so it goes to the back of the list.

#### `trips.rerun_work_list(p_limit integer default 100, p_settle interval default '2 minutes') returns table(vehicle_id uuid, day date, late_from timestamptz, tenant_id uuid)`
Queued vehicle-days whose last late batch is at least `p_settle` old (a flush finishes before the rebuild) and
whose late record the live engine has passed at a quiet point: its open trip started after `late_from`, or it has
no open trip and its cursor is at or past `late_from`. A late record inside the open trip waits for that trip to
close. Active vehicles of active tenants, oldest queued first. Read only, no lock; `rerun_apply`'s revision check
keeps two workers on one row correct. `p_limit` 1..1000 (`RD400 limit_invalid`), `p_settle` 0 to 1 hour
(`RD400 settle_invalid`). `tenant_id` is the vehicle's tenant, so the worker re-runs each day under that tenant's
engine (`engine_version_for`).

#### `trips.rerun_attempt_failed(p_vehicle uuid, p_day date) returns void`
Sends a queued vehicle-day whose re-run failed for a reason of its own to the back of `rerun_work_list`: only the
row's `queued_at` moves, to now(), so a row that fails every time takes one slot per pass over the queue instead of
heading every page. `late_from`, `revision` and `touched_at` are kept, so the next attempt reads the same window and
a late batch stored meanwhile still makes an older apply `rerun_stale`. A row already gone (another apply took it)
stays gone. Raises nothing.

#### `trips.rerun_window(p_vehicle uuid, p_day date) returns table(imei text, from_at timestamptz, until timestamptz, late_from timestamptz, revision integer, zone_set_version integer, zones jsonb, trips jsonb, routes jsonb)`
One row. `from_at` is a quiet point before `late_from`: the latest end of a closed trip the late record cannot
continue (any `close_reason` but `gap` or `stale`), looked for from the operating day before `late_from`'s, or the
start of `late_from`'s operating day when that is later and no stored trip spans it. A trip closed by `gap` or
`stale` is stepped past, so a trip cut short by a tracker going dark is in `trips` and is rebuilt with its late tail,
keeping its id when the rebuilt trip has the same start. When a trip spans the day's start and no quiet end is in
reach, `from_at` is the latest end of a closed trip before `late_from`, else the day's start. `until` is the start of the open trip, else 1 microsecond past the cursor.
A day-bounded row (`trips.rerun_back_fill`, 0057) stops sooner: `until` is the least of that, the end of the stored
closed trip running over the end of the row's operating day, and, when no trip does, that day's end. Replay positions in
(`from_at`, `until`) with the engine started empty at `from_at`. `trips` is every stored closed trip starting
inside the window, `[{id, started_at, ended_at}]` in start order, both times in the fixed-width UTC form; `rerun_apply`
must account for each, as kept (`id` on a rebuilt trip with the same start) or gone. `imei` is the device linked at
`late_from`; zones and routes are as `trips.history_plan`'s. Pass `revision` back to `rerun_apply` unchanged. Errors in order:
`RD404 vehicle_not_found`, `RD404 rerun_none`, `RD409 rerun_not_ready`, `RD409 zones_unpublished`.

#### `trips.rerun_positions(p_vehicle uuid, p_after timestamptz, p_until timestamptz, p_limit integer default 5000) returns setof telemetry.position_t`
The window's positions after `p_after` (exclusive; null from the beginning) and before `p_until` (exclusive; null no
end), across the vehicle's device links: each position is read under the link in force at its time, so a swapped
device feeds the right vehicle. Never a quarantined row. Ordered by (time, seq); a time group is never split by the
limit, which is clamped to 1..5000. Page with the last row's time. Raises nothing.

#### `trips.rerun_apply(p_vehicle uuid, p_day date, p_revision integer, p_from_at timestamptz, p_until timestamptz, p_engine_version integer, p_trips jsonb, p_gone uuid[], p_stage interval default '30 minutes', p_excursions jsonb default '[]') returns table(written integer, deleted integer, kept_referenced integer, rematched integer, unmatched integer, moved integer)`
Replaces the window's stored closed trips with the rebuilt ones, all or nothing. `p_trips` is at most 500 trips in
`engine_apply`'s shape, each closed (`done` or `short`, with a reason and its version's `reasons`), each with `id`: the stored trip it replaces
(its start and end may move) or null for a new one. `p_gone` is the stored trips no rebuilt trip replaces. `p_stage` is
`payments.job_process_inbox`'s stage window.
- Refused with nothing written: `RD409 rerun_stale` when the queue row's revision is not `p_revision`, the kept ids
  and `p_gone` are not exactly the stored closed trips starting inside (`p_from_at`, `p_until`), or a rebuilt trip's
  start is already another trip's, a gone one's included; `RD409 engine_moved` when the engine has no state, its cursor is more than 1
  microsecond before `p_until`, or a live trip starts before `p_until`; `RD409 outside_window` when a rebuilt trip
  starts outside the window or ends after `p_until`, or an excursion leaves at or before `p_from_at` or ends after
  `p_until`. Read the window again on any of them.
- The stored excursions leaving inside (`p_from_at`, `p_until`) are replaced by `p_excursions` (at most 500, the
  window's rebuilt ones); the audit row counts them in `excursions`.
- A kept trip is updated in place by `id`, its start, end and operating day moved to the rebuilt trip's, so its
  payments, assignments, alerts and learned visit stay joined. Its matched payments a move leaves outside it (after
  its end, or before its start by more than `p_stage` when it leaves a known zone, else before its start) are placed
  again as a gone trip's are. Its `expected_cents` waits for the nightly refresh.
- A gone trip's matched payments are placed again by the inbox rule (the trip in progress at `trans_time`, else the
  first departure from a known zone within `p_stage` after it), else unmatched with "no trip around that time". Its
  other payments, assignment rows and alerts move to the rebuilt trip in progress at its start, if any. It is then
  deleted when nothing points at it, else kept and counted in `kept_referenced`.
- The vehicle's unmatched payments with no trip and a `trans_time` in (`p_from_at` - `p_stage`, `p_until`], left so
  because their trip came late, are placed by the same rule and become `matched` with no reason; one no trip covers
  stays as it was. `rematched` counts both kinds; the audit row's `from_unmatched` counts these alone. They leave the
  hand-assignment list.
- `taken_cents` is recomputed for every trip a payment joined or left. The queue row is deleted and one audit row
  `trips.rerun_applied` (no actor) names the window and the counts. No event, SMS, engine state, cursor or odometer
  change.
- A day-bounded row whose last rebuilt trip (the latest start in `p_trips`) closes as `gap`, which is how the replay
  cuts a trip still open where the window ends, queues the next operating day again unless it is after today: from
  that trip's start, day-bounded. A row already queued keeps its `queued_at` and the earlier `late_from`, and its
  revision grows, as `trips.rerun_back_fill`'s. So the cut trip is rebuilt whole with the next day.
- Locks in the payment jobs' order (the inbox placing lock, the engine state, the queue row, the window's payments
  and those unmatched ones, its trips), so it never deadlocks with them, and the live engine waits on the engine state
  meanwhile. A hand assignment that commits first takes the fare out of the set.
Other errors, checked first: `RD404 vehicle_not_found`, `RD400 window_invalid` (`p_from_at` not before `p_until`),
`RD400 stage_invalid`, `RD400 trips_invalid`, `RD400 trip_times_invalid`.

#### `trips.thresholds_active() returns trips.engine_thresholds`
The state machine's (engine version 2) thresholds in force: the newest row of `trips.engine_thresholds`, whole, so a
new threshold is a migration and no signature change. Columns: `version`, `zone_debounce_pings` int, `stopped_below_kmh`
int, `first_checkpoint_window_s` int, `confirm_travel_m` numeric, `timeout_fallback_s` int, `min_sats` int, `max_hdop`
numeric (null: no HDOP check), `jump_kmh` numeric, `jump_min_m` numeric, `max_gap_s` int, `stop_min_s` int,
`checkpoint_radius_m` int, `checkpoint_ratio_completed` numeric, `duration_low_factor` numeric, `duration_high_factor`
numeric, `km_range_fraction` numeric, `timeout_factor` numeric, `note`, `created_by`, `created_at`. Version 1 holds the
study's starting values (2, 5, 600, 1000, 10800, 4, null, 180, 200, 1800, 20, 100, 0.80, 0.6, 2.0, 0.20, 2.0). Read it
at the start of each batch and stamp nothing with it yet. Engine version 1 ignores it. Raises nothing.
Since 0078 also `arrive_min_stay_s` int 0..300 and `arrive_stay_m` numeric 10..150: entering a terminus is an arrival
only once the vehicle's fixes in the zone stay within `arrive_stay_m` of the latest for `arrive_min_stay_s`, and a
vehicle that leaves without such a stay passed through. 0 arrives on entry, as before; every version, version 1
included, carries 0 and 50, so the stay is off until a new version sets it.
Since 0080 also `park_radius_m` numeric 0..10000, read by engine version 3 alone: a run that outlives
`timeout_fallback_s` while the vehicle stands parked ended when it stopped; if it never went farther than
`park_radius_m` from the terminus it left, it was a move to where the vehicle parks, a `positioning` noise run, not a
trip. 0 is off, and every version carries 0, so nothing changes until a new version sets it.
Since 0080 also `edge_m` numeric 0..300, read by engine version 3 alone and only while `arrive_min_stay_s` is set: a
trip that stands for the arrival stay within `edge_m` outside a terminus's circle, then leaves back towards where it
started without entering, arrived at that terminus on reaching the edge, and the run on from there is judged as any
departure. 0 is off, and every version carries 0.

## Role `rada_api`: trips

### `trips.list_for_day(p_actor uuid, p_tenant uuid, p_day date, p_vehicle uuid default null, p_before uuid default null, p_limit integer default null) returns setof trips.trip_t`
Member with `fleet_view`. The trips of one operating day (03:00 to 03:00 Nairobi, `core.operating_day_bounds`),
newest first by `started_at`, then `id`, optionally for one vehicle. A member with a `vehicle_scope` sees only
their plates; a vehicle outside the scope, or of another tenant, yields no rows rather than an error, because
this is a list. Pages (since 2026-10-30, replacing the four-argument form): `p_before` is the last trip id of the
previous page, and one this call would not list (another day, another vehicle filter, out of scope, another
tenant's, unknown) gives no rows, so a cursor cannot probe; `p_limit` 1..500, else `RD400 limit_invalid`, and null
for the whole day.
`expected_cents` and `taken_cents` are null unless `payments.sees_money` (the member's `payments_view` and the
package's `payments`), here and in `trips.trip_get` and `trips.live_for_tenant`; every other column is unchanged
and the read is never refused for it.
Since 2026-11-02 the three reads also carry what the engine wrote (migrations 0053 and 0055): `reasons`, each
reason a Partial trip failed (`'{}'` on version 1 trips and on Completed ones, never null), and
`threshold_version`, `departure_odometer_m`, `arrival_odometer_m`, `km_source` (`can` or `gps`),
`checkpoints_passed` and `checkpoints_total`, null where the engine sent none. An arrival reading may be below the
departure one after a device swap or reset. A trip's events are not on `trip_t`.

### `trips.trip_get(p_actor uuid, p_tenant uuid, p_trip uuid) returns trips.trip_t`
Member with `fleet_view`. `RD404 trip_not_found` for an unknown trip, one of another tenant, or one on a
vehicle outside the actor's scope.

### `trips.trip_checkpoints_get(p_actor uuid, p_tenant uuid, p_trip uuid) returns table(idx smallint, lat double precision, lon double precision, passed_at timestamptz, counted boolean)`
Member with `fleet_view`, with the access and answers of `trips.trip_get` (one check, `trips.visible_trip`):
`RD404 trip_not_found` for an unknown trip, one of another tenant, or one on a vehicle outside the actor's scope,
with the same message and hint for all three. The route checkpoints the engine judged a closed trip against, the
snapshot in `trips.trip_checkpoints` (migration 0061), one row per checkpoint ordered by `idx` (1 to 8, the route's
order): `passed_at` is the trip's first passage, null when missed, and `counted` marks the checkpoints in the
in-order run that `checkpoints_passed` counts, so a passage out of order has `passed_at` and is not counted. No rows
for a trip that was not judged against a learned route (a live trip, a close other than a judged arrival, or a
version 1 trip); that is not an error. Kept off `trip_t`, so the day list stays light. Granted to rada_api in step
with app's service call.

### `trips.trip_track(p_actor uuid, p_tenant uuid, p_trip uuid, p_limit integer default 5000) returns setof telemetry.position_t`
Member with `fleet_view`, with the access and answers of `trips.trip_get` (one check, `trips.visible_trip`): `RD404
trip_not_found` for an unknown trip, one of another tenant, or one on a vehicle outside the actor's scope, same
message and hint for all three. The raw fixes the owner app draws a trip's track from, oldest first by
`(time, seq)`: those of every device linked to the trip's vehicle while it was linked (`fleet.vehicle_devices`), so
a device swap mid-trip draws as one line, from `started_at` to `ended_at` (to now for a live trip), never a
quarantined one. `p_limit` is clamped to 2..5000; past it the fixes are thinned evenly, keeping the first and the
last, so a long trip still draws end to end. No rows for a trip with no fixes; that is not an error. The app drops
bad fixes and simplifies the line for display. Granted to rada_api for `GET /trips/{trip_id}/track`.

### `trips.live_for_tenant(p_actor uuid, p_tenant uuid) returns setof trips.trip_t`
Member with `fleet_view`. The open trips of the tenant, one per vehicle at most, for the "on a trip now" tile.

### `trips.expected_for_route(p_actor uuid, p_tenant uuid, p_route_key text, p_at timestamptz default null) returns table(median_cents integer, n integer, hour_band integer)`
Member with `payments_view`, on a package with payments (else `RD403 feature_off`, as the payments reads). What a
trip on that route at that time of day usually takes, with the number of trips behind the number so a screen can
say "based on 12 trips" or stay quiet. Zero rows when the cell has not reached the minimum.

#### `trips.thresholds_set(p_actor uuid, p_expected_version integer, p_changes jsonb, p_note text default null) returns table(version integer, changed boolean)`
A staff super (`engine_thresholds`, super only) sets some thresholds; the others keep their values. `p_changes` is an
object of threshold column name to JSON number (`max_hdop` may be null, to turn the HDOP check off; since 0063
`norm_band_hours` is a JSON array of 1 to 8 strictly ascending whole hours 0..23, each a band's Nairobi start hour,
the last wrapping past midnight to the first, and `norm_min_trips` a whole number 1..1000); `p_note` says why
(1..500 characters). A change is a new version, never an edit: the table is append-only (`RD403 thresholds_immutable`).
Returns the version in force and whether this call wrote it; a change that sets every value to what it is writes
nothing and returns `(active, false)`. Audited as `trips.thresholds_set` with `{from, to, note, changes: {name: [old,
new]}, requeued}`. A new version queues the last 28 operating days of every fitted vehicle for the re-run, as
`trips.rerun_back_fill(p_actor, 28)` does, so the worker rebuilds them under it; `requeued` counts the rows queued or
bumped. A call that writes nothing queues nothing.
Errors: `RD403 not_staff`, `RD403 permission_denied`; `RD409 thresholds_stale` (`p_expected_version` is not the
newest: reload, show the change, set again); `RD400 thresholds_invalid` (not an object, an unknown name or `version`,
`note`, `created_by`, `created_at`, a value that is not a number, null other than `max_hdop`, a fraction for a
whole-number threshold, a value outside its range, `timeout_factor` below `duration_high_factor`, `norm_band_hours` not an array of 1 to
8 ascending hours 0..23, a note out of length).

#### `trips.thresholds_list(p_actor uuid, p_before integer default null, p_limit integer default 50) returns setof trips.engine_thresholds`
Every version, newest first, for the staff screen and its history; keyset on `version` (`p_before` lists the versions
below it). `p_limit` 1..200. Errors: `RD403 not_staff`, `RD403 permission_denied`, `RD400 limit_invalid`.

#### `trips.rerun_back_fill(p_actor uuid, p_days integer default 28) returns integer`
A staff super (`engine_thresholds`) queues the last `p_days` operating days, today included, of every fitted vehicle
for the re-run, after a change to the trip engine (`radactl trips back-fill`). Fitted: an active vehicle of an active
tenant with an engine state. A day is queued only where a device link overlaps it, from the later of the day's start
and the link's start. Each row is day-bounded (0057): its `rerun_window` ends with its day, so each day is rebuilt
once rather than as a window running to now. A row already queued keeps its `queued_at` and the earlier `late_from`,
and its revision grows, so an apply in flight is refused `rerun_stale` and the day is served again; a row a late
record queued stays unbounded. Returns the rows queued or bumped. Audited as `trips.rerun_back_fill` with
`{days, rows}`. Errors: `RD403 not_staff`, `RD403 permission_denied`, `RD400 days_invalid` (null, or outside 1..60).

## Role `rada_api`: legacy history import (0045)

radactl's import of the old listener's records, so the history since a tracker was installed sits in Rada and
proves nothing was lost. Every call is a staff action of a super with `legacy_import` (`identity.assert_staff`,
`RD403` before anything else). Telemetry rows carry `source` `native` (Rada's listener) or `legacy` (this import).

The seam is a device's first native position. No legacy row is written at or after it, so the two sources never
overlap and what Rada received live stays as received. An import writes no `device_events`, `latest`,
`last_seen` or outbox event, so no alert, ignition edge or live card moves. The trips it leads to come from a
bounded replay of the history span, apart from the live engine; `trips.is_history` keeps them out of expected
takings and payment alerts, because nobody paid through Rada for them. The run order is: import, report, back-date
the link, replay.

### `telemetry.legacy_seam(p_actor uuid, p_imei text) returns timestamptz`
The time of the device's first native position, null while it has none. `RD400 imei_invalid`. No audit row.

### `telemetry.legacy_import_batch(p_actor uuid, p_imei text, p_records jsonb) returns table(inserted integer, duplicates integer, rejected integer)`
At most 1000 records (`RD400 batch_too_large`), in the records shape of `telemetry.ingest_batch` plus an optional
`received` (the old listener's receive time). `RD400 imei_invalid`, `RD400 records_invalid`, `RD404
device_unknown`. The rows parse as `ingest_batch` parses them, so its 60-day window holds; a row outside it, or at
or after the seam, counts as `rejected`. One position per `(imei, time, lat, lon, io_hash)`, so a rerun inserts
nothing and counts `duplicates`: retry-safe. `received_at` is `received`, else the record's time, never later than
now. Never quarantined. One audit row per call (`telemetry.legacy_imported`).

### `telemetry.legacy_day_counts(p_actor uuid, p_imei text) returns table(day date, legacy integer, native integer)`
The device's legacy and native positions per UTC day, oldest first, for the import's report. `RD400
imei_invalid`. No audit row.

### `fleet.legacy_backdate_link(p_actor uuid, p_vehicle uuid, p_imei text, p_from timestamptz, p_to timestamptz, p_commissioned_at timestamptz) returns uuid`
Gives a vehicle's tracker link the start its legacy history proves, and records the history span
(`trips.history_spans`, `[p_from, until)`) for the replay. `p_to` null moves the vehicle's open link of this
device back to `p_from` (until = the link's old start); a time creates a closed link `[p_from, p_to)` for a
tracker that has since gone (until = `p_to`). `p_commissioned_at` null leaves the device's date; a time only moves
it earlier. Returns the link's id; audited (`fleet.link_backdated`, with `was_from`).
- `RD400`: `imei_invalid`; `from_invalid` (null); `from_before_first_legacy` (before the device's first legacy
  position, or it has none); `from_after_seam` (at or after the seam or now, or after the open link's start);
  `to_invalid` (not after `p_from`, or after the seam or now); `commissioned_invalid` (in the future).
- `RD404`: `vehicle_not_found`, `device_unknown`.
- `RD409`: `tenant_mismatch` (the device is not in the vehicle's fleet); `device_retired`; `open_link_mismatch`
  (the vehicle's open link is not this device); `already_backdated` (the link already starts there: a retry);
  `link_overlap` (another link of the vehicle or the device covers part of the time); `trips_exist` (a trip
  already starts inside the span); `history_exists` (the vehicle's span belongs to another tracker);
  `engine_behind` (an earlier link of the vehicle still holds a position the live engine has not read).
- The live engine never reads the span: its cursor is raised to just before the old start (a move) or to `p_to`
  (a closed link) and its state cleared, so history is never replayed live, with events. A second window of the
  same tracker widens the span. The vehicle row and its engine state are locked, so two back-dates of one vehicle
  and a live engine batch serialize.

### `trips.history_plan(p_actor uuid, p_vehicle uuid) returns table(tenant_id uuid, imei text, from_at timestamptz, until timestamptz, zone_set_version integer, zones jsonb, routes jsonb)`
What the replay of one vehicle needs: its span, the span's device and the zones and routes the live engine reads
(the tenant's newest published set, as `fleet.zone_set_for_engine`). `routes` (0059) is that set's learned routes,
`[{"id", "origin", "destination", "confidence", "checkpoints": [{"lat", "lon"}]}]` by origin, destination and id:
`origin` and `destination` are ids of two different main zones in `zones`, `confidence` is 0..1 to 3 places, and the
2 to 8 checkpoints are in driving order; `[]` when nothing has been learned. The version covers the routes as it
covers the zones. `RD404 vehicle_not_found`, `RD404 history_none`,
`RD409 zones_unpublished`. No audit row.

### `trips.history_positions(p_actor uuid, p_vehicle uuid, p_after timestamptz, p_limit integer default 5000) returns setof telemetry.position_t`
The span's positions after `p_after` (exclusive; null = from the span's start), as `telemetry.positions_since`:
never a quarantined row, ordered by `(time, seq)`, a time group never split by the limit (clamped to 1..5000),
bounded to the span's device and `from_at <= time < until`. Legacy and native rows alike. `RD404 history_none`.
No audit row.

### `trips.history_apply(p_actor uuid, p_vehicle uuid, p_engine_version integer, p_trips jsonb, p_excursions jsonb default '[]') returns integer`
Writes the closed trips the replay found, at most 500, in the trip shape of `trips.engine_apply`, each `done` or
`short` with a reason and `reasons` as `engine_apply` checks them (`RD400 trips_invalid`, `RD400 trip_times_invalid`). Each starts at or
after `from_at` and ends no later than `until` (`RD409 outside_history`), so the replay cuts a drive at the span's
end. Upserted on `(vehicle_id, started_at)` keeping what payments set, so a rerun with the same engine version and
zones rewrites the same rows: retry-safe. A live trip at that start is never overwritten (`RD409
live_trip_conflict`). The trip's device is the link's at its start. All or nothing. Never touches
`trips.engine_states`, writes no live trip, outbox event or odometer km. `RD404 vehicle_not_found`, `RD404
history_none`. `p_excursions` (at most 500, the replay's excursions) are written the same way and lie inside the
span too (`RD409 outside_history`). Returns the number of trips written; one audit row per call
(`trips.history_applied`, counting `excursions`).

## Automatic zones (migration 0046, 2026-10-31)

The worker learns a tenant's stages and termini from where its vehicles stop, seeded by a public stage catalogue,
and publishes them with no step by the owner. The owner's zones and decisions always win: a zone the owner drew is
never changed, and an automatic zone the owner removed or edited is never brought back or undone. A learned
terminus where a vehicle parks for the night goes in as an ordinary zone, because a trip must never close as done
at the night spot. The layer fills what is left of the 200-zone cap and is never refused room. Every publish, the
owner's or the system's, takes the tenant's zone set lock, so the two never interleave.

### `fleet.stage_catalogue_load(p_actor uuid, p_key text, p_meta jsonb, p_stages jsonb, p_routes jsonb) returns table(stages integer, routes integer, retired integer)`
rada_api, staff with `stage_catalogue` (super, ops). Loads or reloads one catalogue: `p_key` 1 to 40 of
`[a-z0-9-]`; `p_meta` `{title, licence, attribution, source_url, data_date, active}`; 1 to 6000 stages `{id, name,
lat, lon, radius_m 15..150}`; at most 1000 routes `{id, name, short_name, direction_id, headsign, stages}`, each
naming 2 to 300 of this load's stages, at most 100000 references in all. The whole load is checked first, so a bad
file changes nothing (`RD400 catalogue_invalid`, `stages_invalid`, `routes_invalid`). A stage or route missing
from a reload goes inactive and is never deleted. Returns the active stages and routes and the rows this load made
inactive. Audited with the counts (`fleet.stage_catalogue_loaded`, no tenant).

### `fleet.stage_catalogues_list() returns table(key text, title text, licence text, attribution text, source_url text, data_date date, active boolean, updated_at timestamptz)`
rada_api and rada_worker. Every catalogue, active first, newest load first. Public data: no actor.

### `fleet.stage_stops_list(p_catalogue text) returns table(stop_id text, name text, lat double precision, lon double precision, radius_m integer)`
### `fleet.stage_routes_list(p_catalogue text) returns table(route_id text, name text, short_name text, direction_id smallint, headsign text, stops text[])`
rada_worker. The active stages, and the active routes with their stage ids in order, of one catalogue, by id. An
unknown key reads no rows. A route may still name a stage a later reload made inactive; the reader drops it.

### `fleet.auto_zone_sources(p_tenant uuid) returns table(vehicle_id uuid, imei text, from_at timestamptz, until timestamptz)`
rada_worker. Every device link of the tenant's active vehicles, back-dated links included, by vehicle then start;
`until` is null while the link is open. An inactive or unknown tenant reads no rows.

### `fleet.auto_zones_list(p_tenant uuid) returns table(auto_key text, override text, last_seen timestamptz, name text)`
rada_worker. The tenant's automatic layer without retired keys, by key, with what the owner did there: `removed`
or `edited` for the key itself, else that of the nearest removed or edited footprint holding its centre, else null;
and the name the layer last gave the key, so a rebuild keeps a night spot's "Night parking N" rather than renumbering.

### `fleet.zone_set_auto_preview(p_tenant uuid, p_zones jsonb, p_retire text[], p_night jsonb) returns table(version integer, zones jsonb, routes jsonb, changed boolean, demoted integer)`
rada_worker. The set `fleet.zone_set_auto_publish` would leave the engine with, in the shape of
`fleet.zone_set_for_engine`, and nothing kept. It is that publish in a block that is undone, so it takes the same
parameters and raises the same refusals, and `changed` is false when the publish would change nothing.

### `fleet.zone_set_auto_publish(p_tenant uuid, p_zones jsonb, p_retire text[], p_night jsonb) returns table(zone_set_id uuid, version integer, published boolean, zones integer, main integer, demoted integer)`
rada_worker. Records what the worker learned and publishes the result:
- `p_zones`: at most 200 `{key, name 1..60, lat, lon, radius_m 20..20000, main}` with unique keys. A key is
  `stop:<catalogue>:<stop id>`, naming an active stage of an active catalogue, or `cell:<n>:<lat>:<lon>`
  (`RD400 zones_invalid`).
- `p_retire`: at most 1000 keys no longer seen, none of them in `p_zones` (`RD400 zones_invalid`).
- `p_night`: at most 500 `{vehicle_id, spots}` with at most 5 `{lat, lon, radius_m 20..2000}` each, one entry per
  vehicle (`RD400 night_invalid`), each a vehicle of the tenant (`RD404 vehicle_not_found`); an empty list clears
  that vehicle's spots.

The new set is the newest published set's manual zones, filled from the layer, at the next version, with origin
`auto` and no creator. A set equal to the newest published one is not kept: the call returns that set with
`published` false, so a quiet day publishes nothing and the engine recomputes nothing. `RD404 tenant_not_found`
(no such tenant, or one not active); `RD409 zone_set_empty` (nothing learned and nothing drawn) and
`main_zone_required` (no terminus once the night spots are taken out), and then nothing of the call is kept. A kept set is audited and announced as
`fleet.zone_set_published` with `origin` `auto`. `demoted` counts the learned termini published as ordinary zones
because a vehicle sleeps there. The newest set's learned routes are carried onto a kept set as
`fleet.zone_routes_auto_publish` says; the owner's `fleet.zone_set_publish` carries them the same way.

### `fleet.route_learning_tenants(p_after uuid default null, p_limit integer default 200) returns table(tenant_id uuid, zone_set_version integer)`
rada_worker. The active tenants with a published zone set, by tenant id after the keyset `p_after`, each with its
newest published version, which goes back to `zone_routes_auto_publish`. `RD400 limit_invalid` outside 1..1000.

### `trips.route_learning_trips(p_tenant uuid, p_from timestamptz, p_to timestamptz, p_after_started timestamptz default null, p_after_id uuid default null, p_limit integer default 500) returns table(id uuid, vehicle_id uuid, started_at timestamptz, ended_at timestamptz, start_zone text, end_zone text, zone_set_version integer)`
rada_worker. The tenant's trips of engine version 2 or 3 closed as `arrived` or `off_route_end` (an arrival at a
terminus no route learned from the origin ends at, so an origin with routes can learn another), whatever their
validation status, with
`started_at` in [`p_from`, `p_to`), by (`started_at`, `id`) after the keyset (the last row of the page before; both
null from the start). `start_zone` and `end_zone` are zone names, as the trip recorded them, and `zone_set_version` is
the set it was judged under; match names to the zones of the version being learned. A trip's positions are
`trips.rerun_positions(vehicle_id, started_at - 1 microsecond, ended_at + 1 microsecond, 5000)`, paged by the last
position's time. `RD400 range_invalid` (a null bound, `p_from` not before `p_to`, a span over 92 days, or half a
keyset); `RD400 limit_invalid` outside 1..1000. Served by `trips_by_tenant_start`.

### `trips.route_norm_trips(p_tenant uuid, p_from timestamptz, p_to timestamptz, p_after_started timestamptz default null, p_after_id uuid default null, p_limit integer default 500) returns table(id uuid, route_key text, started_at timestamptz, ended_at timestamptz, status text, close_reason text, stale_close boolean, distance_m integer, departure_odometer_m bigint, arrival_odometer_m bigint)`
rada_worker (migration 0063, the learning job's route norms). The tenant's trips of engine version 2 or 3 that are
not live and have a route key, with `started_at` in [`p_from`, `p_to`), by (`started_at`, `id`) after the keyset
(the last row of the page before; both null from the start): the route key, times, status, how the trip closed,
whether it was closed stale, its GPS distance and its odometer at departure and arrival. Nothing else is filtered:
which trips count towards a norm is the worker's rule (`rada/trips/norms.py`: done, closed as arrived, not stale, a
positive duration). `RD400 range_invalid` (a null bound, `p_from` not before `p_to`, a span over 92 days, or half a
keyset); `RD400 limit_invalid` outside 1..1000.

### `trips.route_norms_apply(p_tenant uuid, p_rows jsonb) returns integer`
rada_worker (0063). Replaces the tenant's route norms with the learning job's latest, after the routes are published
(or found unchanged). `p_rows` is an array of at most 5000 objects with exactly the keys `route_key`
(`^[a-z0-9-]{1,60}$`), `band` (the band's start hour, 0..23), `trips` (1 or more), `duration_p25_s`,
`duration_p50_s`, `duration_p75_s` (whole seconds 0..604800, ascending), `distance_p25_m`, `distance_p50_m`,
`distance_p75_m` (whole metres 0..2000000, ascending) and `distance_source` (`odometer` or `gps`), one row per route
and band. `[]` clears the tenant's norms. Returns the rows written. The old rows are deleted and the new ones inserted
in one transaction, so a reader sees the old set or the new one, never a mix; each row gets `computed_at = now()`.
The worker sends only bands with at least `norm_min_trips` trips under the thresholds it read; the call accepts any
`trips` of 1 or more, and `trips.route_norms_for` hides a band below the active `norm_min_trips`. So raising the
threshold takes effect at once through the read, and lowering it waits for the next learning pass. `RD400
norms_invalid` (not an array, too many, an object of the wrong shape, a value out of range or out of order, two rows
for one route and band, or a tenant that does not exist).

### `fleet.zone_routes_auto_publish(p_tenant uuid, p_zone_set_version integer, p_routes jsonb) returns table(zone_set_id uuid, version integer, published boolean, routes integer, requeued integer)`
rada_worker. Publishes the routes the learning found for a tenant (0059):
- `p_zone_set_version`: the published version the learning read its zones from. Not the newest published one is
  `RD409 routes_stale`: learn again from the new version.
- `p_routes`: at most 100 `{origin, destination, confidence 0..1, trips_seen, days_seen, vehicles_seen (whole,
  0..1000000), checkpoints: 2..8 {lat, lon} in driving order}`. `origin` and `destination` are ids of two different
  main zones of that version; two routes may share both ends. Anything else is `RD400 zone_routes_invalid`. `[]`
  clears the routes.

Routes equal to the newest set's (ends, confidence to 3 places, checkpoints in order) are not kept: the call returns
that set with `published` false and `requeued` 0, so a quiet week recomputes nothing. A change of the counts alone is
such a week, and the set keeps the counts of the learning that published it. Otherwise a new version is published
with the same zones (new ids, same keys) and `p_routes` on them, learned now, with origin `routes` and no creator,
audited as `fleet.zone_routes_published` and announced as `fleet.zone_set_published` with `origin` `routes`. The
tenant's last 28 operating days are queued for the re-run (`requeued` vehicle-days, as `trips.thresholds_set`).
`RD404 tenant_not_found` for no such tenant or one not active, so a tenant suspended after
`fleet.route_learning_tenants` listed it gets nothing. Both zone publishes carry the newest set's routes onto their
new set: each end goes to
the zone of the new set with the same automatic key, else the only one with the same name (trimmed, any case), and
a route whose ends do not both land on two different main zones is dropped until the learning finds it again. Their
audit rows count `routes` carried and `routes_dropped`.

### `alerts.auto_zones_hold_set(p_actor uuid, p_days integer) returns void`
rada_api, staff with `platform_settings`. How many days, 0 to 30 (default 3), a tenant's `no_payment` and
`low_payment` alerts notify nobody after its first automatic zone set (`RD400 hold_invalid`; null is refused, 0
switches the hold off). Audited with the old and new value.

## Named stages (migration 0079, 2026-12-03)

The names passengers use for a stage, which no dataset holds (research 2026-12-03, items 4 and 5). The user reversed
the 2026-11-04 "no owner naming" decision on 2026-12-03: owners and managers suggest a name for one of their fleet's
places, staff approve it before any other fleet sees it, and staff enter names collected from customers. An active
named stage names every fleet's automatic zones inside its radius from the next automatic zone run on, ahead of the
catalogue stop and the geocoder (`rada.trips.naming`); a fleet's own rename of a zone (`fleet.zone_overrides`) still
wins for that fleet.

Tables:
- `fleet.named_stages(id, name, aliases, lat, lon, radius_m, source, catalogue, stop_id, status, version, created_by,
  created_at, updated_by, updated_at)`: platform data, no RLS. `source` is `customer`, `owner` or `catalogue`;
  `status` is `active` or `retired`, never deleted; `radius_m` 20..500; at most 10 aliases.
- `fleet.named_stage_versions(stage_id, version, change, name, aliases, lat, lon, radius_m, status, reason,
  suggestion_id, changed_by, changed_at)`: one row per version, written by `fleet.named_stage_record` in the same
  transaction as the change. `change` is `created`, `edited`, `approved`, `retired` or `restored`.
- `fleet.stage_suggestions(id, tenant_id, zone_id, zone_name, lat, lon, name, note, status, suggested_by,
  suggested_at, decided_by, decided_at, decision_note, stage_id)`: tenant data under forced RLS. `status` is `open`,
  `approved`, `rejected` or `withdrawn`. The zone's name and centre are kept as they were, because zone ids change
  with every published version.
- `fleet.stage_name_settings(id, candidates_within_m, radius_default_m, updated_by, updated_at)`: one row, seeded
  400 m and 100 m as the research recommended; staff with `platform_settings` set it.

Text rule (`fleet.stage_text`): trimmed, runs of spaces made one, no control or bidi character and no phone number
(`alerts.phone_shaped`); a name or alias is 1..60 characters, a note or reason 1..300. Aliases equal to the name or
to an earlier alias, ignoring case, are dropped. Two active stages may not share a name at one place, a centre
inside either radius (`RD409 stage_exists`); writes to named stages take turns on one transaction lock.

### `fleet.stage_candidates(p_actor uuid, p_tenant uuid, p_zone uuid) returns table(kind text, stage_id uuid, catalogue text, stop_id text, name text, aliases text[], lat double precision, lon double precision, distance_m integer, covers boolean)`
`rada_api`. Member with `zones_edit` and no vehicle scope; `p_zone` is a zone of the newest published set. Active
named stages (`kind` `stage`) then active catalogue stops (`kind` `catalogue`) within the staff-set distance of the
zone's centre, nearest first, at most 20; `covers` says whether the centre is inside the stage's radius. Errors:
`RD403` from `tenancy.assert_member`; `RD404 zone_not_found` (a draft or older zone, another fleet's, none, or a
scoped actor).

### `fleet.stage_suggest(p_actor uuid, p_tenant uuid, p_zone uuid, p_name text, p_note text) returns fleet.stage_suggestion_t`
`rada_api`. Member with `zones_edit` and no vehicle scope. Opens a suggestion for a zone of the newest published
set. One open suggestion per place per fleet (within 50 m of the zone's centre); the same name and note again
returns the open one. Audited (`fleet.stage_suggested`) in the fleet's activity. Errors: `RD403`; `RD404
zone_not_found`; `RD400 name_invalid`, `note_invalid`; `RD409 suggestion_open`, `suggestions_full` (50 open).

### `fleet.stage_suggestion_withdraw(p_actor uuid, p_tenant uuid, p_suggestion uuid) returns fleet.stage_suggestion_t`
`rada_api`. Member with `zones_edit` and no vehicle scope. An open suggestion becomes `withdrawn`; again changes
nothing. Audited (`fleet.stage_suggestion_withdrawn`). Errors: `RD403`; `RD404 suggestion_not_found`; `RD409
suggestion_state`.

### `fleet.stage_suggestions_list(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}') returns setof fleet.stage_suggestion_t`
### `fleet.stage_suggestions_count(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}') returns bigint`
`rada_api`. Member with `zones_edit`; a scoped member gets no rows and 0. Filter keys `status`, `limit` (1..200,
default 50) and `offset`; anything else is `RD400 filter_invalid`. Newest first, the id breaking ties.

### `fleet.staff_stage_suggestions_list(p_actor uuid, p_filter jsonb default '{}') returns setof fleet.stage_suggestion_t`
### `fleet.staff_stage_suggestions_count(p_actor uuid, p_filter jsonb default '{}') returns bigint`
`rada_api`. Staff with `stage_catalogue`. Every fleet's suggestions of one status (default `open`); open ones oldest
first, decided ones newest first. Same filter as the fleet's list. Errors: `RD403`; `RD400 filter_invalid`.

### `fleet.stage_suggestion_approve(p_actor uuid, p_suggestion uuid, p_stage uuid, p_version integer, p_name text, p_aliases text[], p_radius_m integer, p_note text) returns fleet.stage_suggestion_t`
`rada_api`. Staff with `stage_catalogue`. With `p_stage` null, a new stage of source `owner` at the suggestion's
centre (`p_radius_m` null takes the staff-set default); else the stage named takes `p_name` and `p_aliases` (all of
them) at a new version, `p_version` being the version it was read at (`p_radius_m` null keeps its radius). The
stage's version row (`approved`, with the suggestion's id) and the suggestion's approval are one transaction.
Approving an approved suggestion onto the same stage again is a retry. Audited (`fleet.stage_suggestion_approved`,
in the fleet's activity, and `fleet.named_stage_approved`). Errors: `RD403`; `RD404 suggestion_not_found`,
`stage_not_found`; `RD400 name_invalid`, `aliases_invalid`, `note_invalid`, `place_invalid`; `RD409
suggestion_state`, `stage_retired`, `version_conflict`, `stage_exists`.

### `fleet.stage_suggestion_reject(p_actor uuid, p_suggestion uuid, p_reason text) returns fleet.stage_suggestion_t`
`rada_api`. Staff with `stage_catalogue`. The reason (1..300) is shown to the fleet. The same reason again is a
retry. Audited (`fleet.stage_suggestion_rejected`). Errors: `RD403`; `RD404 suggestion_not_found`; `RD400
note_invalid`; `RD409 suggestion_state`.

### `fleet.named_stage_create(p_actor uuid, p_name text, p_aliases text[], p_lat double precision, p_lon double precision, p_radius_m integer, p_source text, p_catalogue text, p_stop_id text, p_reason text) returns fleet.named_stage_t`
`rada_api`. Staff with `stage_catalogue`. `p_source` is `customer` or `catalogue`; `p_reason` (who said it) is
required; `p_catalogue` and `p_stop_id` both or neither. Version 1, with its version row and audit
(`fleet.named_stage_created`). A retry by the same actor with the same values returns the stage it made. Errors:
`RD403`; `RD400 name_invalid`, `aliases_invalid`, `note_invalid`, `place_invalid`, `source_invalid`,
`stop_unknown`; `RD409 stage_exists`.

### `fleet.named_stage_update(p_actor uuid, p_stage uuid, p_version integer, p_name text, p_aliases text[], p_lat double precision, p_lon double precision, p_radius_m integer, p_reason text) returns fleet.named_stage_t`
`rada_api`. Staff with `stage_catalogue`. A full replace at the next version (`fleet.named_stage_edited`); the same
values change nothing whatever the version. Errors: `RD403`; `RD404 stage_not_found`; `RD400 name_invalid`,
`aliases_invalid`, `note_invalid`, `place_invalid`; `RD409 stage_retired`, `version_conflict`, `stage_exists`.

### `fleet.named_stage_set_status(p_actor uuid, p_stage uuid, p_version integer, p_status text, p_reason text) returns fleet.named_stage_t`
`rada_api`. Staff with `stage_catalogue`. Retires (`fleet.named_stage_retired`) or restores
(`fleet.named_stage_restored`); the status it has changes nothing. Errors: `RD403`; `RD404 stage_not_found`; `RD400
status_invalid`, `note_invalid`; `RD409 version_conflict`, `stage_exists`.

### `fleet.named_stages_list(p_actor uuid, p_filter jsonb default '{}') returns setof fleet.named_stage_t`
### `fleet.named_stages_count(p_actor uuid, p_filter jsonb default '{}') returns bigint`
`rada_api`. Staff with `stage_catalogue`. Filter keys `status`, `q` (any part of the name or an alias, any case),
`near` (`{lat, lon}`), `within_m` (50..5000, only with `near`, default the candidate distance), `limit` (1..500,
default 100), `offset`. Nearest first with `near`, else by name. Errors: `RD403`; `RD400 filter_invalid`.

### `fleet.named_stage_get(p_actor uuid, p_stage uuid) returns fleet.named_stage_t`
### `fleet.named_stage_history(p_actor uuid, p_stage uuid, p_limit integer default 50) returns table(version integer, change text, name text, aliases text[], lat double precision, lon double precision, radius_m integer, status text, reason text, suggestion_id uuid, tenant_name text, changed_by_name text, changed_at timestamptz)`
`rada_api`. Staff with `stage_catalogue`. The history is newest first, `p_limit` 1..200; an approval names the fleet
whose suggestion it was. Errors: `RD403`; `RD404 stage_not_found`; `RD400 filter_invalid`.

### `fleet.staff_stage_candidates(p_actor uuid, p_lat double precision, p_lon double precision, p_within_m integer default null) returns table(...)`
`rada_api`. Staff with `stage_catalogue`. As `fleet.stage_candidates`, around any point; `p_within_m` 50..5000, null
for the staff-set distance. Errors: `RD403`; `RD400 place_invalid`.

### `fleet.stage_name_settings_get(p_actor uuid) returns table(candidates_within_m integer, radius_default_m integer, updated_at timestamptz, updated_by_name text)`
### `fleet.stage_name_settings_set(p_actor uuid, p_candidates_within_m integer, p_radius_default_m integer) returns void`
`rada_api`. Reading needs `stage_catalogue`, setting `platform_settings`. Candidate distance 50..2000 m, default
radius 20..500 m, both required; audited with old and new values (`fleet.stage_name_settings_set`); the same values
again change nothing. Errors: `RD403`; `RD400 settings_invalid`.

### `fleet.named_stages_active() returns table(id uuid, name text, lat double precision, lon double precision, radius_m integer)`
`rada_worker`. Every active named stage, for the automatic zones' naming. Machine path: no actor, no audit.

## Rules preview (migration 0081, 2026-12-04)

Before a fleet moves to new trip rules, it sees, vehicle by vehicle and day by day, the trips as built next to the trips
the proposed rules would build from the same GPS. The worker builds one preview per fleet each night; nothing here
writes `trips.trips`, and going live stays `trips.thresholds_set` and `trips.engine_version_set`.

Tables:
- `trips.rules_proposals(version, engine_version, overrides, note, created_by, created_at)`: platform data, no RLS,
  written only by migrations. `overrides` is an object whose keys are among `loop_max_m`, `loop_merge_s`,
  `arrive_min_stay_s`, `arrive_stay_m`, `park_radius_m`, `edge_m`, `stage_min_stay_s` and `stage_hop_m`, applied on
  top of the thresholds in force. Version 1 is engine 3 with 60, 50, 4000 and 150 for `arrive_min_stay_s` to
  `edge_m`. Version 2 (migration 0083) is engine 3 with 300, 50, 4000 and 150: a terminus visit arrives only on a turn
  back or a five-minute wait. Version 3 (migration 0084) is version 1 with `stage_min_stay_s` 300 and `stage_hop_m`
  3000: the five-minute wait applies at a zone of kind stage only, and a run from one stage to another that never got
  3 km from where it left is a positioning run, not a trip. Its termini are version 2's, copied by migration 0085.
- `trips.rules_proposal_termini(proposal_version, tenant_id, name, lat, lon, radius_m, kind, created_at)`: tenant data
  under forced RLS, written by operations. Termini a proposal adds for one fleet, seen only by that proposal's
  replay: a same-named zone of the preview's zone set is replaced, any other is added, and each is a terminus.
  `radius_m` is 25 to 2000 and `kind` is `terminus` or `stage`.
- `trips.rules_previews(id, tenant_id, built_at, from_at, until_at, zone_set_version, live_engine,
  live_threshold_version, proposal_version, proposed_engine, compares_current)`: tenant data under forced RLS. The
  window is at most 8 days. The newest seven per tenant are kept. `compares_current` is true for a preview that
  replayed the rules in force; the reads and the due list count only those.
- `trips.rules_preview_trips(preview_id, tenant_id, vehicle_id, side, operating_day, started_at, ended_at, start_zone,
  end_zone, status, close_reason, distance_m, zone_set_version)`: tenant data under forced RLS, gone with its preview
  or its vehicle. `side` is `built` (the trips as the fleet saw them), `current` (the rules in force replayed on the
  preview's zone set) or `proposed`. `zone_set_version` is the zone set the trip was judged on.

### `trips.rules_proposal_active() returns trips.rules_proposals`
For rada_worker. The newest proposal. Raises nothing.

### `trips.rules_proposal_termini(p_tenant uuid, p_version integer) returns table(name text, lat double precision, lon double precision, radius_m integer, kind text)`
For rada_worker. The termini proposal `p_version` adds for `p_tenant`, by name. None is an empty result. Raises nothing.

### `trips.rules_preview_tenants(p_since timestamptz, p_limit integer default 1) returns table(tenant_id uuid)`
For rada_worker. Active tenants with a vehicle fitted now and no `compares_current` preview built at or after `p_since`, the longest
without one first. The worker passes the start of its operating day. Raises `RD400 limit_invalid` (no `p_since`, or a
limit outside 1..1000).

### `trips.rules_preview_save(p_tenant uuid, p_from timestamptz, p_until timestamptz, p_zone_set_version integer, p_live_engine integer, p_live_threshold_version integer, p_proposal_version integer, p_proposed_engine integer, p_vehicles uuid[], p_trips jsonb) returns uuid`
For rada_worker. Writes one preview whole, with `compares_current` true, and returns its id. The built side is copied
here from `trips.trips` with each trip's own zone set: the closed trips of `p_vehicles` that started in
`[p_from, p_until)`. `p_trips` holds the current and proposed sides, an array of at most 20000 objects with `side`
(`current` or `proposed`), `vehicle_id`, `started_at`, `ended_at`, `start_zone`, `end_zone`, `status`, `close_reason`
and `distance_m`; their zone set is `p_zone_set_version` and each one's day is `core.operating_day(started_at)`. Then the tenant's previews beyond the newest seven
are deleted with their trips. Raises `RD400 preview_invalid`.

### `trips.rules_preview_latest(p_actor uuid, p_tenant uuid) returns table(preview_id uuid, built_at timestamptz, from_at timestamptz, until_at timestamptz, zone_set_version integer, live_engine smallint, live_threshold_version integer, proposal_version integer, proposed_engine smallint, proposal_note text)`
For rada_api, `fleet_view`. The newest preview and what it compared; no row before the first one. Raises the
`tenancy.assert_member` errors.

### `trips.rules_preview_days(p_actor uuid, p_tenant uuid) returns table(preview_id uuid, vehicle_id uuid, plate text, operating_day date, built_trips integer, built_done integer, built_km numeric, built_zone_sets integer[], current_trips integer, current_done integer, current_km numeric, proposed_trips integer, proposed_done integer, proposed_km numeric)`
For rada_api, `fleet_view`. The newest `compares_current` preview, one row per vehicle and operating day with a trip
on any side; km to one decimal. `built_zone_sets` lists the zone sets that day's built trips were judged on, lowest
first, empty with none. A member with a `vehicle_scope` sees only those plates. By plate, then the newest day first. At
most the fleet's vehicles times eight rows, so not paged. Raises the `tenancy.assert_member` errors.

### `trips.rules_preview_day(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_day date) returns table(preview_id uuid, side text, started_at timestamptz, ended_at timestamptz, start_zone text, end_zone text, status text, close_reason text, distance_m integer)`
For rada_api, `fleet_view`. Every side's trips of one vehicle and operating day in the newest `compares_current`
preview: built, then current, then proposed, each side by `started_at`, at most 750 rows. A vehicle outside the scope, of another fleet or unknown gives no rows,
as in `trips.list_for_day`. Raises the `tenancy.assert_member` errors.

## Role `rada_api`: payments inbox

Money arrives as an HTTP request from Safaricom, and the first rule is that **nothing is lost and nothing is
judged at the door**. `payments.inbox_append` takes the raw request body as bytes, before any parsing, and never
refuses on content: a malformed body, a duplicate confirmation and an outright attack all become rows, because a
payment we cannot parse is a payment we must still be able to find tomorrow. Parsing, signature checking and
matching happen afterwards, each recording its verdict on the inbox row.

Deduplication is **not** done here. Two confirmations with the same `TransID` must both be recorded, because the
second one is evidence of a retry and sometimes of a replay; the decision that only one of them is a payment
belongs to `payments.job_process_inbox`.

### `payments.inbox_append(p_source text, p_raw bytea, p_headers jsonb default '{}', p_peer text default null, p_door_shortcode text default null) returns bigint`
Returns the inbox id. `p_source` is `daraja_c2b`, `daraja_billing` (since 0034: the billing confirmation URL,
with its own path secret), `daraja_status`, `sms` or `manual` (`RD400 source_invalid`); `p_raw` is 1 byte to 64 KiB (`RD400 raw_too_large`); `p_headers` is a jsonb object
under 8 KiB with the headers worth keeping (never an Authorization value); `p_peer` is the client address. The
row is append-only: a trigger refuses any change to `raw`, `source` or `received_at`
(`RD403 inbox_immutable`). No audit row, because the row is itself the record. `p_door_shortcode` (since 0052) is
the shortcode in the Daraja path the body came in on, kept as `door_shortcode`: 5 to 7 digits, on `daraja_c2b` or
`daraja_billing` only (`RD400 door_invalid`); null for any other door, and the 4-argument call stores no door.

### `payments.inbox_mark_parsed(p_inbox bigint, p_trans_id text, p_parsed jsonb) returns text`
The adapter parsed the body. `p_trans_id` is 1 to 40 characters of `[A-Za-z0-9]` (`RD400 trans_id_invalid`);
`p_parsed` is the normalised object the matcher will use, with `amount_cents` as an integer, `trans_time` as a
UTC timestamp, `shortcode`, optional `account_ref` and a masked payer. `RD404 inbox_not_found`;
`RD409 inbox_state` when the row was already judged. Returns the verdict (since 0052; `void` before): `parsed`,
or `mismatch` when the row has a door and `p_parsed ->> 'shortcode'` differs from it (a missing shortcode differs
too). A mismatch goes through `inbox_mark_mismatch` with error `shortcode_mismatch`, so it raises the same high
`payment_signature_mismatch` alert, and keeps `trans_id` and `p_parsed` as evidence; nothing is raised, because
the verdict is recorded. So the webhook and the sweeper get one door check, and a caller's own compare is no
longer needed.

### `payments.inbox_mark_unparseable(p_inbox bigint, p_error text) returns void`
### `payments.inbox_mark_mismatch(p_inbox bigint, p_error text) returns void`
The body could not be parsed, or its signature did not match. Both keep the raw bytes and record why, in up to
200 characters. A mismatch also appends `security.alert` with rule `payment_signature_mismatch`, because a body
that fails a signature check is either a bug in the adapter or someone probing the webhook.

### `payments.status_result_append(p_trans_id text, p_conversation_id text, p_raw jsonb) returns bigint`
The result of asking Safaricom about a transaction we were unsure of. Stored next to the inbox rather than
merged into it, because it answers a question rather than reporting a payment. Idempotent on
`(trans_id, conversation_id)`.

## Role `rada_worker`: payments

### `payments.inbox_stuck_list(p_limit integer default 100) returns table(id bigint, source text, raw bytea, headers jsonb, peer text, received_at timestamptz)`
For the stuck-inbox sweeper (DB-03): rows still `new` for longer than `payments.inbox_stuck_after()` (15 minutes),
oldest first, with the bytes as they arrived. A row set aside by `payments.inbox_sweep_failed` counts from the moment
it was set aside, so it lists after every row stuck before then, and the rows set aside go round in turn
(`order by coalesce(swept_at, received_at), id`). A younger row is left to the webhook that is judging it. `p_limit` is
1..500 (`RD400 limit_invalid`). Rows are locked `for update skip locked` for the caller's transaction: list and mark
in one transaction and two sweepers never take one row. Called on its own (autocommit), the locks end with the
statement, so `skip locked` guards the listing, not the work: two sweepers can list one row. The guard is the mark:
a second mark is `RD409 inbox_state`, so a body is still judged once. Do not lean on `skip locked` for
exclusivity. A row of a source nobody can judge yet is listed on every call until it is set aside; while
`daraja_c2b` is the only source that writes to the inbox none exists, and a source filter comes with the first
second source. The sweeper judges each body with `inbox_mark_parsed`,
`inbox_mark_unparseable` or `inbox_mark_mismatch`, the same procedures as the API role (shapes above), so one
parser decides whenever a body arrives. Rows stuck in `parsed` need no sweep: they wait for `job_process_inbox`.

### `payments.inbox_sweep_failed(p_inbox bigint) returns void`
For the stuck-inbox sweeper (0060): a row it listed but could not judge this time (its judging raised, or its source
has no adapter) is set aside, `swept_at` = the moment of the call, so the next `inbox_stuck_list` lists it after the
rows stuck before then and a run of rows that never get a verdict cannot hold newer stuck payments back. Raises
nothing: an unknown row, or one judged since it was listed, is left as it is. Call it in a transaction that commits;
a rolled-back set-aside is lost with it, and the row heads the list again. Only `swept_at` changes, never the
evidence.

### `payments.job_process_inbox(p_limit integer default 200, p_settle interval default '45 minutes', p_stage interval default '30 minutes') returns table(pending integer, duplicates integer, rejected integer, matched integer, unmatched integer, collected integer, mismatched integer)`
Turns parsed inbox rows into payments, then places each waiting payment on its trip once the trips around it are
final (changed 2026-10-23 on the app's review: a fare paid at the stage arrives before the engine has written the
trip it pays for). Since 0034 it returns two more counts at the end (the file drops the five-column shape on
upgrade): `collected`, payments to a shortcode on Rada's collection list in force at the payment's `trans_time`,
whichever door they came through, stored as state `collection` with no tenant, vehicle or trip, never rejected
for their time or size (`billing.job_apply_receipts` holds those for staff); and `mismatched`, `daraja_billing`
rows whose shortcode is not on the list, which never become payments (the inbox row is marked mismatch,
`not_a_collection_shortcode`, and `core.collection_shortcode_add` sends it back to parsed once the number is
listed). For each inbox row, in `received_at` order:

1. **Dedupe on `trans_id`.** `payments.payments.trans_id` is unique system-wide, and the insert is
   `on conflict do nothing`. A second confirmation of the same TransID is counted as a duplicate, the inbox row
   is marked `accepted` pointing at the payment that already exists, and nothing else happens. This is the one
   rule that must never be relaxed: Safaricom retries, and a double-counted fare is money the owner did not
   take.
2. **Find the vehicle** with `fleet.vehicle_by_payment_target(shortcode, account_ref, trans_time)`, which
   resolves against the payment target that was in force at the time of the payment, not the one in force now.
   No vehicle means the payment is stored `unmatched` with no tenant, and it stays visible to staff for manual
   handling; it is never dropped. A vehicle means it is stored **`pending`**: the vehicle's money, not yet on a
   trip.
3. A row whose `amount_cents` is not positive, or whose `trans_time` is more than 7 days from `received_at`, is
   stored `rejected` with a reason rather than matched, and counted.

Then, for each `pending` payment whose vehicle's engine cursor (`trips.engine_states.cursor_time`) is at least
`p_settle` past its `trans_time` (from `p_stage` to 6 hours, `RD400 settle_invalid`; it must cover the stage
window plus the time the engine takes to confirm a departure), oldest first. `p_stage` is how long before a
departure a fare paid at the stage still belongs to that trip, 1 minute to 2 hours (`RD400 stage_invalid`); it is
the worker's to set from the measured stage dwell, and the hand assignment below accepts the widest it may be.
Only one pass at a time places payments: a pass that does not get the transaction advisory lock (tried, never
waited on) still accepts inbox rows and leaves the placing to the other, so two workers never deadlock on trips.

4. **Find the trip**: the vehicle's trip whose window contains `trans_time`, or, when none does, the next trip
   that starts within `p_stage` and from a zone (a fare paid at the stage before departure). Found: the payment
   becomes `matched` and `amount_cents` is added to the trip's `taken_cents`. Not found: `unmatched`, "no trip
   around that time". The payment is taken `for update skip locked` and re-checked as `pending` under the lock, so
   a reversal, a hand assignment or a second worker cannot race the match, and the trip row is taken
   `for update`, so two workers cannot both add a fare to it.
5. A payment still `pending` a day after `trans_time` (a tracker that stopped reporting, or a vehicle the engine
   has never run for) becomes `unmatched`, "no trip data for that time", so it reaches the hand-assignment list.
   When the data does come, step 4 takes it again once the vehicle's cursor is `p_settle` past it, as it takes a
   pending one: found, it is `matched` and counted in `matched`; not found, only its reason becomes "no trip around
   that time", it is not counted again, and the matcher never takes it again. A fare assigned by hand is never
   taken.

Each phase takes at most `p_limit` rows per pass. Idempotent: re-running after a crash re-reads the same inbox rows
and the unique `trans_id` makes every repeat a duplicate. Returns the counts for the worker's log and metrics:
payments stored `pending`, duplicates, rejected, payments matched this pass, and payments that became
`unmatched` this pass by either route.

### `payments.job_invariants(p_day date default null) returns table(name text, ok boolean, detail jsonb)`
The checks that must hold for a day's money, for the ops canary and the morning check. `p_day` defaults to
yesterday's operating day. One row per check, each `ok` or not, with the numbers behind it; the last two are
about the pipeline as of now, whatever `p_day` is:

- `inbox_accounted`: every inbox row of the day is in a terminal state (`accepted`, `unparseable`, `mismatch`,
  `rejected`), none left `new` or `parsed`.
- `trans_ids_match`: the count of **distinct** TransIDs among accepted inbox rows equals the count of payments
  for the day. Distinct, because Safaricom retries confirmations and a retry is not a missing payment.
- `trip_totals`: for every trip of the day, `taken_cents` equals the sum of its matched and assigned payments.
- `vehicle_day_totals`: for every tenant and vehicle with closed trips on the day, or a row in
  `trips.vehicle_days`, the row equals those trips summed (trips, paid runs, expected, distance, paid runs' distance, taken); a missing
  row counts as zeros (detail: the vehicle-days out of step).
- `inbox_stuck`: no inbox row has waited more than 15 minutes in `new` or `parsed` (detail: count and oldest).
- `pending_overdue`: no payment has been `pending` more than 25 hours; the matcher expires them at 24, so one
  older means the matcher is not running (detail: count and oldest).

Read checks by name, not by position; a check may be added.

Payment `state` is `pending` (vehicle known, trip not yet decided), `matched`, `unmatched`, `assigned`, `rejected`
or `reversed`.

It reports rather than raises: a canary that cannot report is worse than a failing invariant.

## Role `rada_api`: payments

### `payments.list_for_day(p_actor uuid, p_tenant uuid, p_day date, p_vehicle uuid default null) returns setof payments.payment_t`
Member with `payments_view`. The payments of one operating day, newest first, scope-aware like every vehicle
read. A payment with no vehicle is not in a tenant and therefore never appears here; staff see those through
`payments.unmatched_list`. Then the package must have `payments` (`RD403 feature_off`).

### `payments.unmatched_count(p_actor uuid, p_tenant uuid default null, p_q text default null) returns bigint`
How many unmatched payments the same search reaches. Access and errors as `payments.unmatched_list`.

### `payments.unmatched_list(p_actor uuid, p_tenant uuid default null, p_limit integer default 100, p_offset integer default 0, p_q text default null) returns setof payments.payment_t`
`p_limit` is held to 1..500. `p_offset` is a whole number from 0, and `p_q` is up to 32 characters: any part of the
M-Pesa code, the account reference or the plate, any case, spaces ignored, compared as literal text; anything else
is `RD400 filter_invalid`. Newest first, the id settling equal times.
With `p_tenant`: member with `payments_assign` and no vehicle scope sees the unmatched payments that resolved to
their tenant but no trip. A member with a vehicle scope is `RD403 permission_denied` (user decision 2026-10-23:
owners and unscoped managers reconcile money nobody has placed). With `p_tenant = null`: staff with
`customer_billing_edit` sees every unmatched payment, including those with no tenant at all, which is where a wrong
shortcode lands. With `p_tenant`, the package must also have `payments` (`RD403 feature_off`); the staff path is
never gated by a package.

### `payments.assign_unmatched(p_actor uuid, p_tenant uuid, p_payment uuid, p_trip uuid, p_reason text) returns payments.payment_t`
Member with `payments_assign` and no vehicle scope. Attaches an unmatched payment to one of the tenant's trips by
hand. A member with a vehicle scope is `RD403 permission_denied` before any lookup, so the answer is the same for
any payment and trip. **Refused when the vehicle was not on that trip
at the payment's time**, that is more than 2 hours before the trip started (the widest stage window
`job_process_inbox` may be given) or more than 30 minutes after it ended (`RD409 payment_time_outside_trip`),
because the whole value of the number is that it is not guessed; the reason (1 to 200 characters) is required and audited,
and the assignment is kept in `payments.assignments` with who did it. The payment becomes `assigned`, not
`matched`, so a report can always separate measured from stated. The trip's `taken_cents` grows by the amount.
The `payments.assigned` audit row carries `vehicle_id` (the trip's) and `vehicle_was` (the vehicle whose till the
money reached), because a hand assignment may move a fare onto another plate.
Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`,
`feature_off` (the package lacks `payments`), `payment_not_found`, `payment_state`, `trip_not_found`, `reason_invalid`, `payment_time_outside_trip`.

### `payments.mark_reversed(p_actor uuid, p_payment uuid, p_reason text) returns payments.payment_t`
Staff with `customer_billing_edit`. Safaricom reversed the transaction. The payment becomes `reversed`, its
amount is subtracted from the trip it was on, and the reason is audited. A payment is never deleted and the
reversal is never silent: the event `payments.reversed` goes on the outbox so the owner can be told. Since 0034
it also accepts a `collection` payment (money to one of Rada's shortcodes, no tenant or trip);
`billing.job_apply_receipts` unwinds its receipt, if it has one, in its own transaction.

### `payments.cash_handin_get(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_day date) returns setof payments.cash_handin_t`
Member with `payments_view`. The cash recorded for that vehicle and operating day, with the `version` a
correction must state; zero rows when none is recorded. Scope-aware: a vehicle of another tenant or outside the
member's scope is `RD404 vehicle_not_found`. Then the package must have `payments` (`RD403 feature_off`).

### `payments.cash_handin_set(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_day date, p_amount_cents integer, p_note text, p_expected_version integer) returns payments.cash_handin_t`
Member with `cash_record`, and the package must have `payments` (`RD403 feature_off`, after the vehicle
lookup). What the conductor handed over in cash for that vehicle and operating day, in
integer cents, 0 to 10000000 (`RD400 amount_invalid`). One row per vehicle and day, and the call replaces it
whole: every argument is required, `p_note` null means no note, so nothing is cleared by leaving it out. It is a
money row two people edit, so it carries a version: `p_expected_version` is the `version` read with
`cash_handin_get`, or null when that returned no row. A stale version, or a null one where a hand-in exists, is
`RD409 cash_handin_version` (HTTP 409: read again and show the person the current figure); each write adds one
to the version. A retry of a write that did succeed is therefore also 409, and the read shows it landed. The
audit row keeps the old and the new amount and note. The day must be within the last 31 days and not in the
future (`RD400 day_invalid`).

### `payments.hesabu_count(p_actor uuid, p_tenant uuid, p_day date, p_q text default null) returns bigint`
How many vehicles the same search lists that day. Access and errors as `payments.hesabu`.

### `payments.hesabu(p_actor uuid, p_tenant uuid, p_day date, p_limit integer default null, p_offset integer default 0, p_q text default null) returns table(vehicle_id uuid, plate text, trips integer, expected_cents bigint, mpesa_cents bigint, cash_cents bigint, variance_cents bigint)`
`p_limit` is held to 1..500, null for every vehicle. `p_offset` is a whole number from 0, and `p_q` is up to 32
characters: any part of the plate, any case, spaces ignored, compared as literal text; anything else is
`RD400 filter_invalid`. In plate order, the id settling a shared plate.
Member with `payments_view`. The day's reckoning, one row per vehicle in scope that is active now or has a figure
that day (a paid run, M-Pesa or a hand-in), so selling or retiring a vehicle never changes a past day: how many paid runs
(`trips.is_paid_run`: closed by `arrived`, `short_turn` or `returned_to_origin`, the rule expected takings also use), what those trips
were expected to take (from `trips.expected_takings`, zero where there is no published median), what arrived by
M-Pesa, what was handed over in cash, and the
variance against expectation. This is the screen the owner opens first, so it is one query and it never
guesses: a vehicle with no published expectation shows zero expected rather than an estimate. M-Pesa and cash are
`payments.vehicle_day_takings`, the rule the reports share: every payment whose vehicle is known except rejected
and reversed ones, since money that reached the vehicle's till is the vehicle's whether or not a trip was found for
it (a dead tracker cannot take a day's fares off the number). Matched and assigned money counts on its trip's
operating day, read as the trip's `taken_cents`, so a trip that crosses 03:00 keeps its fares beside it; pending
and unmatched money counts on its own day. Then the package must have `payments` (`RD403 feature_off`).

## Alerts (published 2026-10-23, revised the same day on the adapters and app reviews, implemented the same day)

Three things live here. **Alerts** are facts about a tenant's fleet worth a human's attention, one row per incident:
`dedupe_key` is unique per tenant, so raising the same incident twice records an occurrence, never a second alert.
**Notifications** are an outbox of messages to people, claimed by the worker with `skip locked`, capped per tenant
per operating day, held through quiet hours, expiring when stale, and never storing a phone number: the claim
resolves the destination at send time. The **SMS budget** is the platform's durable cost meter, the database half
of the adapters' `CostMeter` port, shared by every process so a restart cannot reset the day's spend, with a share
reserved for OTP so an alert storm cannot lock anyone out of login. Rules about *when* to alert are SQL jobs the
worker calls on a timer, idempotent through the dedupe key, so the worker holds no timers of its own.

Composite types: `alerts.alert_t` = `id uuid, tenant_id uuid, vehicle_id uuid, plate text, trip_id uuid, kind text,
severity text, title text, body text, payload jsonb, status text, occurrences integer, raised_at timestamptz,
last_seen_at timestamptz, acknowledged_at timestamptz, acknowledged_by uuid, resolved_at timestamptz,
resolved_by uuid, resolution_note text`; `alerts.notification_t` = `id bigint, tenant_id uuid, alert_id uuid,
user_id uuid, channel text, template text, severity text, status text, attempts integer, last_error text,
created_at timestamptz, not_before timestamptz, expires_at timestamptz, sent_at timestamptz, delivery text,
delivery_reason text, delivery_at timestamptz`. The last three are what the provider last reported for a `sent`
notification (`delivered`, `failed` or `unknown`; the failure reason; when that state was recorded), and null until a
report arrives.

Vocabularies: `template` is `[a-z_.]` up to 40 characters and `kind` up to 34, so `alert.<kind>` is a template
(the worker owns the list, so a new kind needs no migration); `severity` is `info`, `warning`, `critical`; alert `status` is `open`, `acknowledged`,
`resolved`; `channel` is `sms` or `push` (beside the SMS row, never instead of it). Notification
`status`:

| Status | Meaning | Leaves by |
|---|---|---|
| `queued` | waiting for `not_before` | claim; expiry |
| `claimed` | a worker holds it until `lease_until` | `notification_mark`; `notification_release` before `begin_send`; the sweep when the lease runs out |
| `parked` | held by a platform condition (tenant cap, budget, provider balance, no contact) until `not_before`, or with no `not_before` until it expires | claim once `not_before` passes; expiry; a staff budget or cap raise wakes it at once |
| `sent` | the provider accepted it | terminal |
| `failed` | permanent error, five temporary failures, or the recipient left the tenant | terminal |
| `unknown` | the outcome is indeterminate; never resent | terminal |
| `expired` | not sent before `expires_at` | terminal |

`last_error` is a stable snake_case code (`^[a-z][a-z0-9_]{0,63}$`), never provider prose; the codes the database
itself writes are `tenant_cap`, `no_contact`, `alert_resolved`, `alert_acknowledged`, `recipient_inactive`,
`recipient_out_of_scope`, `recipient_muted`, `claim_expired`,
`no_push_token`, `expired` and `provider_ref_taken` (on a `sent` row, see `notification_mark`).

**A notification's life.** `notification_claim_batch` takes `queued` rows, and `parked` rows whose `not_before` has
passed, that have not expired. Under the claim it does what the worker would otherwise have to ask about:
- it drops a row whose alert was closed in the app before the SMS went out (since 2026-10-30): resolved gives
  `failed` `alert_resolved`, and acknowledged gives `failed` `alert_acknowledged` unless the row is `critical`,
  which still goes out. Neither takes a slot of the daily cap;
- it resolves the destination (the recipient's current phone; none: the row is `parked` `no_contact` and retried
  hourly, so adding a phone releases it). A `push` row's destination is the newest live push token of the
  recipient's active devices that still hold a live mobile session (`identity.push_destination`, the rule
  `notify_members` queued it by), and the row keeps that device in `push_device_id`; none, because the phone's
  session ended while the row waited: `failed` `no_push_token`. A push row never takes a slot of the SMS cap;
- it drops a row whose recipient is no longer an active member of the tenant (`failed` `recipient_inactive`);
- it drops a row queued by `notify_members` whose recipient has since lost the permission it was sent for, or the
  vehicle from their scope, or `payments_view` for a money alert's row (`failed` `recipient_out_of_scope`, never
  returned): the row keeps the permission, the vehicle and the alert, and the claim applies the same rule
  `notify_members` chose the recipient by (`alerts.recipient_entitled`, money from the alert's kind);
- it drops a row about an alert whose kind its recipient turned off after it was queued (`failed` `recipient_muted`,
  never returned), by the rule `notify_members` chose by (`alerts.member_muted`);
- it takes a slot of the tenant's daily SMS cap the first time an `sms` row is claimed. Over the cap the row is
  `parked` `tenant_cap` until the next operating day; a retried row never takes a second slot.

Between 21:00 and 06:30 Nairobi only `critical` rows are claimed. The window is one row of
`alerts.settings`, read through one function.

The worker then calls `notification_begin_send`, sends, and marks the outcome. `begin_send` is the fence. A claim
that expires before it provably sent nothing, so the sweep requeues it. A claim that expires after it may have
reached the provider, so the row becomes `unknown` and is never resent. The fence is the notification row's lock,
so it holds however slow the worker is, and it does not depend on the SMS meter. It keys on the claim, not the
worker: every claim issues a new `claim_token`, which `begin_send` and `mark` require, so a sender whose claim
was taken back cannot pass the fence once the row is claimed again, even under the same worker name.

**Delivery reports** (DB-20, migration 0032). A `sent` row keeps the provider's id for its message (`provider`,
`provider_ref`, from `notification_mark`). The provider later posts what became of the message to the API, which
keeps it with `delivery_report_record` in `alerts.delivery_reports`, by the same key. That table is platform-wide,
because the provider posts every report of the account to one URL, OTP ones included. It holds a state and a
failure reason from the adapters' closed vocabulary, never a phone number or provider prose. A report is kept
whether or not its notification has been marked yet, so the order of the two never matters. A report never changes
the notification: `sent` stays `sent`, and nothing is resent on `failed`. An `unknown` row (a lost response) has no
ref, so no report settles it, and the operator reconciles it from the provider's message log.

**Settings.** One row, `alerts.settings`, seeded by the migration with the user's numbers (confirmed 2026-10-26):
SMS budget 50000 cents (KES 500) a day, 500 messages a day, 50 SMS per tenant a day, a notice share of 70 %, an
OTP share of 80 % and quiet hours 21:00 to 06:30, with critical always sent. Staff change it; there is no "no
limit" state.

### Role `rada_worker`: alerts

#### `alerts.raise_alert(p_tenant uuid, p_kind text, p_severity text, p_dedupe_key text, p_title text, p_body text, p_vehicle uuid default null, p_trip uuid default null, p_payload jsonb default '{}', p_notify boolean default true, p_expires_in interval default '12 hours') returns table(alert_id uuid, is_new boolean, notifications integer)`
Machine path, no actor. New key: the alert is stored `open`, `alerts.raised` goes on the outbox, and when
`p_notify` it fans out through `alerts.notify_members` with permission `alerts_manage`, template `alert.<kind>`,
params `{alert_id, kind, severity, title, body, plate}`, dedupe `alert:<id>`, the alert's severity and
`p_expires_in`. The alert's `operating_day` is its trip's, else today's. A null `p_notify` means true. Existing key: `occurrences + 1`, `last_seen_at = now()`, nothing else, `is_new = false`,
`notifications = 0`. A resolved alert is not reopened, because the key names the incident. It is never gated by
package itself, so a caller that raises for a tenant filters by `alerts` first, failing closed on null, or passes
`p_notify => false` for a tenant without it; otherwise a Basic tenant gets alert SMS. A new caller brings a test
for that (security, 0037 review). Validation:
- `p_dedupe_key` 1..200 characters (`RD400 dedupe_key_invalid`);
- title 1..120 and body 0..500 characters, neither carrying a phone number (`RD400 text_invalid`);
- payload an object under 8 KiB (`RD400 payload_invalid`);
- kind and severity in their vocabularies (`RD400 kind_invalid`, `RD400 severity_invalid`);
- `p_expires_in` 5 minutes..7 days (`RD400 expiry_invalid`);
- `RD404 tenant_not_found`; `RD404 vehicle_not_found` for a vehicle not of the tenant; `RD404 trip_not_found` for a
  trip not of the vehicle.

#### `alerts.notify_members(p_tenant uuid, p_vehicle uuid, p_permission text, p_template text, p_params jsonb, p_dedupe_key text, p_severity text default 'info', p_expires_in interval default '72 hours', p_alert uuid default null) returns integer`
The one fan-out, for alerts and for notices that are not alerts. Use `vehicles_edit` for install notices,
`payments_view` for reversals and `billing_manage` for billing. One `sms` notification per recipient, and a `push`
one beside it for a recipient `identity.push_destination` finds now (a live push token on an active device that
still holds a live mobile session, the rule the claim sends by), so a member whose phone was signed out, locked or
expired, by whatever path, gets the SMS alone, where a
recipient is an active member of the tenant, whose user is active, whose role holds `p_permission`, and whose
vehicle scope covers `p_vehicle` (a null scope covers everything; a null `p_vehicle` reaches unscoped members
only). When `p_alert` is a money kind (`alerts.is_money_kind`: `no_payment`, `low_payment`) the role must also hold
`payments_view`, so a money alert's SMS reaches only those the app shows it to. No phone number or push token is
read or stored here; the claim resolves it at send time. Each row keeps `p_permission`,
`p_vehicle` and `p_alert`, and the claim applies the same rule again. A member who turned the alert's kind off
(`alerts.preferences_set`) is left out; a notice with no alert, or about a kind not in `alerts.switchable_kinds`
(money, security, install, billing), reaches them whatever they set. Idempotent per recipient on `(tenant, user, channel, dedupe_key)`. Returns how many notifications were
new. `p_permission` must be a tenant permission (`RD400 permission_invalid`). `p_params` is an object under 4 KiB
that must not carry anything shaped like a phone number (`RD400 params_invalid`). Template, severity, dedupe key and
expiry are validated as in `raise_alert` (`RD400 template_invalid`, `severity_invalid`, `dedupe_key_invalid`,
`expiry_invalid`). `RD404 tenant_not_found`, `vehicle_not_found`, and `alert_not_found` for a `p_alert` that is not
the tenant's. "Shaped like a phone number" is one rule, `alerts.phone_shaped`: E.164 with a plus, or a Kenyan
mobile in local or international form, standing alone; a uuid group, an IMEI and a masked payer do not match.

#### `alerts.notification_enqueue(p_tenant uuid, p_user uuid, p_template text, p_params jsonb, p_dedupe_key text, p_channel text default 'sms', p_severity text default 'info', p_expires_in interval default '72 hours') returns table(notification_id bigint, status text, is_new boolean)`
For one named user (an invite, a phone change). Idempotent on `(tenant, user, channel, dedupe_key)`: a repeat
returns the existing row with `is_new = false`. Validation as for `notify_members`, plus
`RD400 channel_invalid`, and `RD400 template_invalid` for any `alert.<kind>` template: an alert's text is queued
only by `raise_alert` through `notify_members`, with its alert, so the money gate applies at queue and claim.
`RD404 user_not_found` unless the user is an active member of the tenant.

#### `alerts.notification_claim_batch(p_worker text, p_limit integer default 50, p_lease_seconds integer default 120) returns table(id bigint, tenant_id uuid, user_id uuid, channel text, template text, params jsonb, attempts integer, alert_id uuid, idempotency_key text, destination text, claim_token bigint)`
Looks at up to `p_limit` (1..500, `RD400 limit_invalid`) claimable rows, ordered by `not_before`, `for update skip
locked`, so two workers never claim one row; parks, fails or claims each as described above, and returns only the
claimed ones, so a batch can return fewer than `p_limit` while more wait. Each is
`claimed` by `p_worker` (1..64 characters of `[A-Za-z0-9:_.-]`, `RD400 worker_invalid`) with a lease of 30..900
seconds (`RD400 lease_invalid`). `idempotency_key` is `ntf:<id>`, stable across attempts, for the gateway and
the SMS meter. `destination` is the recipient's phone in E.164 for an `sms` row and the Expo push token for a
`push` row, never null on a returned row and never stored.
`claim_token` names this claim; pass it to `begin_send` and `mark`, and keep it out of logs as you would the
destination. The day counters of every tenant in the batch are locked in tenant order before any row is judged,
so concurrent claims never deadlock.

#### `alerts.notification_begin_send(p_id bigint, p_claim bigint) returns void`
The worker is about to hand the message to the provider. Only the claim holding the row may call it, named by its
`claim_token`, and a claim whose lease ran out before `begin_send` is no longer held (`RD409 notification_state`
otherwise: skip the row; the sweep requeues it). Repeating it with the same token is a no-op.
`RD404 notification_not_found`.

#### `alerts.notification_release(p_id bigint, p_claim bigint) returns void`
Hands back a row the worker claimed and will not send, such as at shutdown. Only the claim holding the row may
call it, named by its `claim_token`, and only before `begin_send`: the row is `queued` again at once, as the sweep
would queue it once the lease ran out. It keeps its `not_before`, and so its place in the queue. No attempt is
counted, `last_error` is unchanged, and the slot of the tenant's daily cap it took stays with it, so the next
claim takes no second one. A claim whose lease ran out may still release. Repeating it with the same token while
the row is `queued` is a no-op. `RD409 notification_state` when the token does not hold the row, or after
`begin_send` (the message may have reached the provider: mark it instead). `RD404 notification_not_found`.

#### `alerts.notification_mark(p_id bigint, p_claim bigint, p_outcome text, p_error text default null, p_retry_after integer default null, p_provider text default null, p_provider_ref text default null) returns text`
Records what the send did and returns the new status. `p_outcome`:

| Outcome | Requires `begin_send` | New status | Counts an attempt |
|---|---|---|---|
| `sent` | yes | `sent` | yes |
| `retry` | yes | `queued`, `not_before = now() + coalesce(p_retry_after, 60)`; the fifth attempt is `failed` | yes |
| `failed` | yes | `failed` | yes |
| `unknown` | yes | `unknown` | yes |
| `parked` | no | `parked`, `not_before = now() + p_retry_after`, or none when `p_retry_after` is null | no |

The adapters' mapping: `BudgetExceeded` and the provider's `insufficient_balance` → `parked` with their
`retry_after`; other temporary errors → `retry`; permanent → `failed`; indeterminate → `unknown`. Only the claim
holding the row may mark it, named by its `claim_token` (`RD409 notification_state`). Two exceptions keep retries
safe:
- the same claim repeating the outcome it already recorded gets the current status back, so a mark retried
  after a lost connection is safe;
- the claim the sweep turned `unknown` may still record the true outcome.

A repeat changes nothing, whatever provider ref it carries.

With `sent`, pass the gateway's name as `p_provider` and its id for the message as `p_provider_ref`. They are how
delivery reports find the notification (`delivery_report_record`). Pass both or neither, and only with `sent`.
`p_provider` is `^[a-z][a-z0-9_]{0,31}$` and `p_provider_ref` is `^[A-Za-z0-9_.:-]{1,100}$`, the adapters' grammar,
so an id outside it is passed as null by the adapters (`RD400 provider_ref_invalid` otherwise). A ref is unique per
provider. A ref that another notification already holds is a provider fault, not a lost send: the row is `sent`
with no ref and `last_error` `provider_ref_taken`. Two marks racing with one ref leave the second a unique violation
(23505), and its retry takes that path.

Validation: `RD404 notification_not_found`, `RD400 outcome_invalid`, `p_error` a code as above
(`RD400 error_invalid`), `p_retry_after` 1..86400 (`RD400 retry_after_invalid`), `RD400 provider_ref_invalid`.

#### `alerts.job_notifications_sweep() returns table(requeued integer, unknown integer, expired integer)`
Every minute or so. It handles two cases:
- **Claims whose lease ran out.** Without `begin_send` the row goes back to `queued`; no attempt is counted,
  because nothing was sent, and the expiry bounds a row that keeps killing its worker. With `begin_send` it
  becomes `unknown` (`claim_expired`).
- **Unsent rows past `expires_at`.** `queued` or `parked` rows become `expired`.

Rows another transaction holds are skipped, and each case is capped at 5000 rows a call; the next call takes
the rest.

#### `alerts.job_trip_payment_alerts(p_grace interval default '30 minutes', p_lookback interval default '12 hours', p_low_ratio numeric default 0.5) returns table(no_payment integer, low_payment integer, target_missing integer, waiting integer)`
The first rules. A trip is considered when:
- it is a paid run (`trips.is_paid_run`: closed by `arrived`, `short_turn` or `returned_to_origin`);
- it ended between `now() - p_lookback` and `now() - p_grace`;
- its tenant is active and its package has both `alerts` and `payments` (the alerts carry takings). Any other
  tenant raises nothing and is not counted, and a null answer from `billing.feature_enabled` counts as off;
- it has not already raised one of these alerts.

Each considered trip is judged in this order:
1. **No payment target in force when the trip started.** The trip is skipped (counted in `target_missing` on every
   run), and one `payment_target_missing` alert (info) is raised per lapse. The dedupe key is
   `payment_target_missing:<vehicle>:<lapsed>`, where `<lapsed>` is the id of the target that ended last before the
   trip started, or `never`. A resolve during the same lapse holds; a till that is fixed and lapses again is a new
   alert. Later runs do not count occurrences on it.
2. **Not judgeable yet.** The trip is counted as `waiting` and left for the next run while any of these holds:
   - an inbox row received at or before `ended_at + p_grace` is still `new` or `parsed`;
   - no inbox row at all has arrived after that instant (proof the callback path was alive past it);
   - except that a row waiting more than 15 minutes while a row received after it has a verdict is stuck, not in
     flight: it holds back nobody (one bad body must not silence every tenant) and `payments.job_invariants`
     reports it as `inbox_stuck`; while no later row has a verdict the parser may be down and the row still counts;
   - the vehicle still has a `pending` payment at or before `ended_at`.
3. **Judged.** No M-Pesa on the trip raises `no_payment` (warning, dedupe `no_payment:<trip>`). Otherwise, with
   a published `expected_cents`, takings under `p_low_ratio` of it raise `low_payment` (info, dedupe
   `low_payment:<trip>`).

Only the first alert of a kind for a vehicle in an operating day notifies anyone. The rest are stored with
`p_notify = false` and listed in the app. While a tenant's first automatic zone set is younger than
`alerts.settings.auto_zones_hold_days` (default 3, `alerts.auto_zones_hold_set`), its `no_payment` and
`low_payment` alerts are raised and listed but notify nobody: the termini they are judged against were learned,
not drawn. An alert raised during the hold stays silent and never counts as the day's first, so the first one
after the hold still notifies. Trips of a tenant that is not `active` are not considered. The four
returned numbers count trips: raised `no_payment`, raised `low_payment`, skipped for a missing target, and left
waiting. Runs serialise on a transaction advisory lock; a run that finds the lock
held returns zeros. Ranges:
- `p_grace` 5 minutes..6 hours and `p_lookback` 1..48 hours and longer than the grace (`RD400 window_invalid`);
- `p_low_ratio` 0.1..0.9 (`RD400 ratio_invalid`).

A trip still not judgeable when it leaves the lookback window is never judged, on purpose: after a long outage
the alert would be news to nobody, and `waiting` is the number ops watch.

#### `alerts.job_tracker_silent(p_silent_for interval default '30 minutes', p_limit integer default 500, p_parked_for interval default '3 hours') returns table(raised integer, considered integer)`
Raises `tracker_silent` (warning) for a vehicle whose tracker has gone quiet. Each vehicle's window is `p_silent_for`
when its latest fix has ignition on (`telemetry.latest.ignition = 1`), and `p_parked_for` when it is off or unknown
(null), so a parked tracker that reports only at its on-stop period does not alert every night. A vehicle is
considered when:
- it is `active` and has a device linked now, for longer than its window;
- the device is the tenant's, is neither quarantined nor `retired`, and has sent at least one record (a
  `telemetry.latest` row), so a device that never reported raises nothing;
- the device's `devices.devices.last_seen` (moved by every ingest and every session start) is older than
  `now()` minus its window;
- its tenant is `active` with the `alerts` feature; a null answer from `billing.feature_enabled` counts as off.

One alert per silence: the dedupe key is `tracker_silent:<vehicle>:<last_seen in microseconds since the epoch>`, so
a re-run or an overlapping run adds nothing, and a tracker that reports and goes quiet again raises a new alert.
The title is `<plate>: tracker silent` and the body `No position for over <N> minutes.`, where N is the window that
applied; the payload is `{last_seen_at, last_fix_at, ignition, since}`, with `ignition` the latest fix's (0, 1 or null) and
`since` equal to `last_seen_at`, the key the API reads (migration 0069 copied it into the alerts raised before). The
worker passes the two windows from `alerts.rules_current` on every run, so staff change them at
`alerts.rules_set`, not in the worker's environment.

When the latest fix's outside power (`telemetry.latest.io` key `66`, millivolts) is under
`alerts.settings.tracker_power_lost_volts`, read on each call, the body is `The tracker lost power. No position for
over <N> minutes.` and the payload adds `reason` = `power_lost` and `power_mv`, the reading. The API shows `reason`,
never the reading. A reading that is missing, not a number, or at or over the threshold leaves the body and the payload
as they were. The title, severity, dedupe key and switch are the same either way, and an alert already raised keeps its
words.
Silences that already raised are left out before the page is cut, oldest silence first, so repeat while
`considered` equals `p_limit`. `raised` counts new alerts. Ranges: `p_silent_for` 10 minutes..24 hours
(`RD400 window_invalid`), `p_limit` 1..1000 (`RD400 limit_invalid`), `p_parked_for` from `p_silent_for` to 24
hours (`RD400 parked_invalid`). `p_parked_for` is last with a default, so a call naming only the first two keeps
working.

#### `alerts.job_idle_at_terminus(p_limit integer default 200) returns table(raised integer, considered integer, resolved integer)`
Raises `idle_at_terminus` (warning) for a vehicle standing at a terminus longer than the usual wait there, and
resolves those whose vehicle has moved on. Every threshold is read from `alerts.settings` (`alerts.rules_set`) on
each call, never passed. A wait is a vehicle that:
- is `active`, with a device linked now that is the tenant's, neither quarantined nor `retired`, and heard within
  `tracker_silent_minutes` (a silent tracker is `tracker_silent`'s alert);
- has as its newest trip a closed one (`done` or `short`) that ended in a `main` zone of kind `terminus` or
  `stage`, so learned, drawn and phone-named places alike, never a night spot or a service place (the zone of that
  name in the published set the trip was built with, else the newest published set), at least `idle_min_minutes`
  ago and after today's `idle_day_start` (Nairobi), so a vehicle parked overnight raises nothing in the morning;
- has reported since the trip ended, from inside that zone;
- belongs to an `active` tenant with the `alerts` feature (a null answer counts as off).

The usual wait at a terminus is learned from the fleet's own trips: for each closed trip that ended there over the
last `idle_lookback_days` operating days, the time until the same vehicle's next trip, when that trip left from the
same zone on the same operating day. Trips saved under one of the zone's `aliases` count, so a renamed terminus keeps
its usual wait. Their median is the usual wait; with fewer than `idle_min_samples` the terminus
has none and nothing is raised there. A wait is raised once it exceeds `idle_factor_pct` percent of the usual wait
and `idle_min_minutes`, and only while Nairobi time is between `idle_day_start` and `idle_day_end`.

One alert per wait: the key is `idle_at_terminus:<trip id>`; waits already raised are left out before the page is
cut, longest first, so repeat while `considered` equals `p_limit` (1..1000, `RD400 limit_invalid`). The alert
carries the vehicle and the trip; the title is `<plate> idle at <zone>` and the body `No trip since HH:MM.`
(Nairobi); a zone name that would put a phone number in the title is skipped. The payload is `{place, since, lat,
lon, radius_m, usual_minutes, idle_minutes, samples}`: `since` is the trip's end, and the zone's centre and radius
are what the resolve step reads.

Each call first resolves, with no actor, up to 1000 `open` or `acknowledged` `idle_at_terminus` alerts whose vehicle
has started a trip after `since` (`resolution_note` `trip_started`) or reported from outside the zone since the alert
was raised (`left_terminus`); their queued notices then fail `alert_resolved` at the claim, so an open
`idle_at_terminus` alert means the vehicle is still standing. `resolved` counts them. A machine path: no audit
record.

#### `alerts.rules_current() returns table(version integer, tracker_silent_minutes integer, tracker_parked_minutes integer, tracker_power_lost_volts integer, idle_factor_pct integer, idle_min_minutes integer, idle_min_samples integer, idle_lookback_days integer, idle_day_start time, idle_day_end time, updated_at timestamptz, updated_by uuid)`
The alert rules' thresholds in force, the one row of `alerts.settings`, for the worker on each run of a rule job,
so a staff change applies without a restart. Read-only, no actor. Columns as `alerts.rules_get`.

#### `alerts.job_prune(p_keep interval default '90 days', p_limit integer default 10000) returns table(notifications bigint, reservations bigint, reports bigint)`
Deletes terminal notifications (`sent`, `failed`, `unknown`, `expired`) and settled SMS reservations older than
`p_keep` (7 to 730 days, `RD400 window_invalid`). Alerts are kept: they are the tenant's history. It also
deletes delivery reports that no notification holds once their last report is 7 days old. That covers an OTP's
report, and a notification's report once the notification itself is pruned, in the same call unless that call
already deleted `p_limit` reports. Each of the three deletes at most `p_limit` rows (1..100000,
`RD400 limit_invalid`), so repeat while any column equals the limit. A notification that a late mark or a retry
moves off a terminal status while the call waits on its row is kept.

### Roles `rada_api` and `rada_worker`: SMS budget (the durable `CostMeter`)

One row per operating day (`alerts.sms_days`) holds the budget, the message cap and the notice share, copied
from `alerts.settings` when the day's first call creates it. It also holds the spend, the open reservations and
the refusals, in total and for OTP alone (`otp_spent_cents`, `otp_messages`, `otp_reserved_cents`,
`otp_reserved_count`). Notice use is the total minus OTP's, so spend settled with no reservation counts against
notices. Each key moves `reserved -> settled -> (reserve) reserved -> settled`.

#### `alerts.sms_budget_reserve(p_key text, p_estimate_cents integer, p_class text) returns table(allowed boolean, refusal text, spent_cents bigint, messages integer, retry_after integer)` (api)
Granted to `rada_api` only, since only the API sends OTP. `p_key` matches `^[A-Za-z0-9:_.-]{1,128}$` (`RD400 key_invalid`), `p_estimate_cents` 0..100000
(`RD400 estimate_invalid`), `p_class` is `otp` or `notice` (`RD400 class_invalid`).

How each key is handled:
- **A key whose reservation is open:** a no-op, allowed.
- **A key settled earlier:** a new attempt, reserved again.
- **Otherwise:** one conditional update of today's row. An `otp` reservation is allowed while spent + reserved +
  estimate stays within the budget and messages + open reservations + 1 within the message cap. A `notice`
  reservation must also keep notice use (spent + reserved + this estimate, minus OTP's) within
  `budget * notice_share_pct / 100`, and the notice messages within `message_cap * notice_share_pct / 100` (integer
  floor), less `security_reserve_pct` (migration 0048, seeded 5, 1..20 and below the share): a notice stops at
  `notice_share_pct - security_reserve_pct` of each, and a `security` reservation (only through
  `sms_budget_reserve_security`) may use the whole `notice_share_pct`, both on the same non-OTP use and read from the
  same locked day row. This entry refuses `security` as `class_invalid`. The rest is OTP's, and an OTP burst past the
  share does not stop notices until the budget itself is spent. An `otp` reservation must keep OTP's own use (spent + reserved + this estimate) within
  `budget * otp_share_pct / 100`, and OTP's messages within `message_cap * otp_share_pct / 100`, so a login flood
  cannot silence every notice for the day. The OTP share is seeded at 80 and held to 50..90.

A refusal returns `allowed = false` with `refusal` set to `budget`, `message_cap`, `notice_share` or `otp_share`,
in that order of precedence (the last two never apply to the same class). The day's refusal counter grows, nothing is reserved, and the procedure never raises for an
exhausted budget. The other columns:
- `spent_cents` and `messages` are the day's totals after the call;
- `retry_after`, on a refusal, is whole seconds to the next 03:00 Nairobi, at least 1; it is null when allowed.

Same-key calls serialise on a transaction advisory lock.

#### `alerts.sms_budget_reserve_notice(p_key text, p_estimate_cents integer) returns table(allowed boolean, refusal text, spent_cents bigint, messages integer, retry_after integer)`
`sms_budget_reserve` with the class fixed to `notice`. This is the only reserve `rada_worker` holds, so the worker
cannot spend OTP's share whatever it passes. `rada_api` holds it too, so `PgCostMeter` has one rule in every
process: a notice calls this entry, and an OTP calls `sms_budget_reserve(key, cents, 'otp')`.

#### `alerts.sms_budget_reserve_security(p_key text, p_estimate_cents integer) returns table(allowed boolean, refusal text, spent_cents bigint, messages integer, retry_after integer)` (worker only)
The reserve with the class fixed to `security`, for the warning to an old number and a security alert. It may use
the whole notice share, the security reserve included, and never OTP's; past it the refusal is `notice_share`.
Granted to `rada_worker` only, so nothing the API starts (an OTP, an invite) can spend the reserve. The reservation
records class `security`; a settle counts it as non-OTP spend.

#### `alerts.sms_budget_settle(p_key text, p_actual_cents integer, p_outcome text) returns void`
`p_outcome` in `accepted`, `rejected`, `temporary`, `permanent`, `indeterminate` (`RD400 outcome_invalid`);
`p_actual_cents` null or 0..100000 (`RD400 estimate_invalid`). By the key's state:
- **Open reservation:** released on the day it was made. For `accepted` and `indeterminate`, that same day gains
  `coalesce(actual, estimate)` and one message. An OTP reservation moves the OTP counters the same way.
- **No reservation:** spend still counts. For a spent outcome, today's row gains `coalesce(actual, 0)` and one
  message, and the key is recorded settled.
- **Already settled:** a no-op, so a settle retried after a lost connection is not a second message.

#### `alerts.sms_budget_status(p_day date default null) returns table(day date, budget_cents bigint, message_cap integer, spent_cents bigint, messages integer, reserved_cents bigint, reserved_count integer, refused integer, notice_share_pct integer, otp_spent_cents bigint, otp_messages integer, otp_reserved_cents bigint, otp_reserved_count integer, otp_share_pct integer, security_reserve_pct integer, security_reserve_cents bigint, security_reserve_messages integer)`
Today by default; a day with no traffic reads as zeros against the configured limits. The `otp_*` columns are
OTP's part of each total, and notice use is the total minus it; `otp_share_pct` is the most of either OTP may use.
`security_reserve_cents` and `security_reserve_messages` are the reserve at the day's limits, as the integer floors
leave it (`floor(limit * share / 100) - floor(limit * (share - reserve) / 100)`), so at a small cap it can be 0. Ops page when OTP has taken half the budget
(`otp_spent_cents + otp_reserved_cents >= budget_cents / 2`). Granted to both roles so
the meter's `healthcheck()` proves the database and the grant before the first OTP needs them.

#### `alerts.job_release_stale_sms_reservations(p_older_than interval default '15 minutes') returns integer` (worker)
An open reservation older than the interval (1 minute..1 day, `RD400 window_invalid`) means the process died
mid-send. The reservation is settled `indeterminate`, its estimate counts as spent, and a late settle for the key
is then a no-op.

### Role `rada_api`: alerts

#### `alerts.list_for_tenant(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}') returns setof alerts.alert_t`
Member with `fleet_view`, scope-aware like every vehicle read (an alert with no vehicle is visible to unscoped
members only). The package must have `alerts` (`RD403 feature_off`, after the membership), here and in
`alert_get`, `acknowledge` and `resolve`, before any lookup, so an alert id probes nothing. Newest first, by `(raised_at, id)`. Filter keys:
- `status`, `kind`, `vehicle` (uuid), `since` (timestamp);
- `before_at` with `before_id`, both or neither, for the next page: alerts strictly before that `(raised_at, id)`;
- `limit` (1..500, default 100).

Anything else is `RD400 filter_invalid`.

The money kinds (`no_payment`, `low_payment`, `alerts.is_money_kind`) are listed only when `payments.sees_money`
(the member's `payments_view` and the package's `payments`), as the trip reads gate their money columns. Without
it they are left out, so a `kind` filter on one gives an empty page, not a refusal; `alert_get`, `acknowledge` and
`resolve` answer `RD404 alert_not_found` for them, through `alerts.visible_alert`.

The kinds the actor turned off for themselves (`alerts.preferences_set`) are left out of their list, whatever the
filter; `alert_get` still opens such an alert by its id, so a link already sent keeps working.

#### `alerts.alert_get(p_actor uuid, p_tenant uuid, p_alert uuid) returns alerts.alert_t`
Member with `fleet_view`. `RD404 alert_not_found` for an unknown alert, one of another tenant, one outside the
actor's scope, or a money kind the actor may not see.

#### `alerts.acknowledge(p_actor uuid, p_tenant uuid, p_alert uuid) returns alerts.alert_t`
#### `alerts.resolve(p_actor uuid, p_tenant uuid, p_alert uuid, p_note text default null) returns alerts.alert_t`
Member with `alerts_manage`, same visibility. The transitions:
- `open -> acknowledged`;
- `open | acknowledged -> resolved`, with a note of up to 200 characters (`RD400 note_invalid`).

Repeating the call on an alert already in the target state returns it unchanged. Acknowledging a resolved alert is
`RD409 alert_state`. Audited.

#### `alerts.notifications_list(p_actor uuid, p_tenant uuid, p_since timestamptz default null, p_limit integer default 100, p_before bigint default null) returns setof alerts.notification_t`
Member with `alerts_manage`: what was sent, parked, failed or expired, so an owner who heard nothing can see why.
Newest first by id. `p_before` is the last id of the previous page; `p_limit` is 1..500 (`RD400 limit_invalid`).
A member with a vehicle scope sees only their own notifications. `delivery`, `delivery_reason` and `delivery_at`
come from the provider's report for the row's ref (`delivery_report_record`), null until one arrives. A report
never changes `status`.

#### `alerts.delivery_report_record(p_provider text, p_provider_ref text, p_state text, p_failure_reason text default null) returns table(result text, notification_id bigint)`
The provider's delivery-report webhook calls it, after `verify_origin` (the path secret) and the body cap; no
actor.
- `p_provider` and `p_provider_ref` are in `notification_mark`'s grammar.
- `p_state` is `delivered`, `failed` or `unknown`.
- `p_failure_reason` is null, or, only with `failed`, a code `^[a-z][a-z0-9_]{0,63}$` from the adapters' closed
  vocabulary, never provider prose. Anything else is `RD400 report_invalid`.

The report is kept by `(provider, provider_ref)` whether or not a notification holds the ref yet. States move only
forward:
- `delivered` is final;
- `failed` may become `delivered` (a delivery is proof, a failure only its absence);
- `unknown` replaces neither.

`result` is one of:
- `recorded`: a new report, or a state that moved;
- `repeat`: the state already held, again, as when the provider retries its callback until it gets a 2xx. The first
  failure reason is kept.
- `ignored`: a state that cannot replace the one held.

Every call counts the report and stamps its last time. `notification_id` is the notification holding the ref, or
null: an OTP's report, or one that arrived before its mark. Log it, never return it to the provider. A report never
changes a notification's status, so a forged one can at most set a delivery state.

#### `alerts.push_receipts_due(p_limit integer default 300) returns table(notification_id bigint, ticket text)`
For the worker's push-receipts job (`rada_worker`). The Expo tickets to ask receipts for, oldest send first: sent
`push` rows of provider `expo`, sent between 15 minutes and 24 hours ago (Expo keeps a receipt about a day), whose
ticket has no delivery report yet. A receipt Expo has not made yet is asked for again on the next run. `p_limit` is
1..1000 (`RD400 limit_invalid`).

#### `alerts.push_receipt_record(p_ticket text, p_state text, p_failure_reason text default null) returns table(result text, notification_id bigint, token_disabled boolean)`
For the same job, one call per receipt. Keeps the receipt exactly as `delivery_report_record` does for provider
`expo`, with the same grammar, `RD400 report_invalid` and state rules, and returns its `result` and
`notification_id`. With `device_not_registered`, it also disables the live push token of the device the row went
to, unless that token was set after the message was sent (the app registered again since); `token_disabled` says
whether it did. Machine path, no audit row; repeating a receipt changes nothing.

#### `alerts.sms_budget_set_v2(p_actor uuid, p_budget_cents bigint, p_message_cap integer, p_tenant_daily_cap integer, p_notice_share_pct integer, p_otp_share_pct integer, p_security_reserve_pct integer) returns void`
As `sms_budget_set` below, the same permission, refusals, wake-up and audit, plus `p_security_reserve_pct` 1..20
and below `p_notice_share_pct` (`RD400 budget_invalid`; the tables hold the same check). The audit's old and new
carry `security_reserve_pct`.

#### `alerts.sms_budget_set(p_actor uuid, p_budget_cents bigint, p_message_cap integer, p_tenant_daily_cap integer, p_notice_share_pct integer, p_otp_share_pct integer) returns void`
Stepped: `sms_budget_set_v2` with the current reserve kept, until the ops CLI moves to `_v2`; a notice share at or
below the reserve is `budget_invalid`.
Staff with `platform_settings` (super and ops, step-up). Limits:
- budget 1..100000000 cents;
- caps 1..1000000;
- notice share 10..90, so OTP always keeps at least a tenth;
- OTP share 50..90, so notices always keep at least a tenth (`RD400 budget_invalid`).

Null is refused, never "unlimited". It takes effect on today's row at once and wakes every row parked
`sms_budget_exceeded`, so a raise during an incident releases the backlog. Audited with the old and new values.

#### `alerts.quiet_hours_set(p_actor uuid, p_start time, p_end time) returns void`
Staff with `platform_settings`. Nairobi local times. Equal times switch quiet hours off; null is refused
(`RD400 quiet_hours_invalid`). Audited.

#### `alerts.tenant_cap_set(p_actor uuid, p_tenant uuid, p_sms_daily_cap integer) returns void`
Staff with `customers_edit`. Overrides the default daily SMS cap for one tenant, 0..100000 (`RD400 cap_invalid`).
Zero silences SMS for that tenant; null removes the override. When the effective cap rises, that tenant's rows
parked `tenant_cap` wake. `RD404 tenant_not_found`. Audited with the old and new effective caps.

#### `alerts.preferences_get(p_actor uuid, p_tenant uuid) returns table(kind text, enabled boolean)`
Member with `fleet_view` (`tenancy.assert_member`, `RD403`). The actor's own switches in that fleet: one row per
kind in `alerts.switchable_kinds` (today `idle_at_terminus`, `tracker_silent`), in its order. Every kind is on until
the member turns it off. No parameter names another member, so no one reads another's switches.

#### `alerts.preferences_set(p_actor uuid, p_tenant uuid, p_switches jsonb) returns table(kind text, enabled boolean)`
Member with `fleet_view`. `p_switches` is a non-empty object of switchable kinds, each `true` (on) or `false` (off);
anything else is `RD400 preferences_invalid`, so a money, security, install or billing kind can never be turned off.
Changes only the actor's own membership and returns every switch after the change, as `preferences_get`. A kind
turned off is not queued for the member by `notify_members`, a row already queued fails `recipient_muted` at the
claim, and `list_for_tenant` leaves it out of their list; the alert is still raised for everyone else. Setting a
switch to what it is changes nothing and writes no audit row; a change is audited with the switches sent. The
switches go with the membership.

#### `alerts.rules_get(p_actor uuid) returns table(version integer, tracker_silent_minutes integer, tracker_parked_minutes integer, tracker_power_lost_volts integer, idle_factor_pct integer, idle_min_minutes integer, idle_min_samples integer, idle_lookback_days integer, idle_day_start time, idle_day_end time, updated_at timestamptz, updated_by uuid)`
Staff with `platform_settings` (`identity.assert_staff`, `RD403`). The thresholds of the alert rules: the
`tracker_silent` windows (ignition on, and off or unknown), the outside power under which that alert says the tracker
lost power, and the `idle_at_terminus` factor, floor, minimum sample count, look-back and Nairobi day window, with the
version a change is made over and who changed them last. Seeded by migration 0069 at 30 and 180 minutes, 200 %, 30
minutes, 10 waits, 28 days and 05:00 to 20:00, and by 0098 at 6 volts: a 24 V vehicle reads 23 to 28 V, a 12 V one stays
over 6 V even while it cranks, and a tracker on its own battery reads under 6 V.

#### `alerts.rules_set(p_actor uuid, p_expected_version integer, p_rules jsonb)` (returns as `rules_get`)
Staff with `platform_settings`; the API asks for a step-up first. `p_rules` names exactly the nine thresholds:
whole numbers for the seven counts and times of day for `idle_day_start` and `idle_day_end`. A missing, unknown or
mistyped key, or a value outside its range (silent 10..1440 minutes, parked from silent to 1440, power lost 1..20 volts, factor 100..1000
percent, floor 5..600 minutes, samples 3..1000, look-back 7..90 days, day start before day end) is
`RD400 rules_invalid`; the ranges are the table's checks, one source. Values equal to those in force return the row
whatever `p_expected_version` says, so a retry after a lost connection is not a conflict; otherwise a version other
than the one in force is `RD409 rules_stale`. A change bumps the version, records the actor and is audited with the
old and new values. The worker reads it on its next run (`alerts.rules_current`).

## Billing (migration 0034, 2026-10-27)

Rada bills each tenant per tracked vehicle per period, on packages staff define, and takes the money in through
its own M-Pesa shortcodes, cash and bank. The design and its reasons are `docs/specs/billing.md` (draft
6) and ADR-0035; this section is the interface. Signatures are copied from the built database, and each entry's
text from its file's header.

Tables. Under forced RLS, per tenant: `billing.accounts`, `account_errors`, `periods`, `subscriptions`,
`tenant_prices`, `invoices`, `invoice_lines`, `credit_notes`, `approvals`, `receipts`, `allocations`, and
`tenancy.tenant_status_log`. Platform data, reached only through the procedures: `billing.packages`, `features`,
`package_terms`, `package_features`, `settings`, `approval_actions`, `approval_rules`, `approval_votes`,
`refunds`, `reconciliations`, `intake_errors`, `statement_lines` and `statement_pulls` (0036, section "Pull"),
and `core.collection_shortcodes` (Rada's own tills and paybills).
Prices, periods, reminders and approval rules are rows staff edit, seeded by 0034, never constants in code.

Rules every caller relies on:
- **Staff movements wait for approval by rule.** Each procedure that moves money or a held receipt, and
  `approval_rule_set`, returns `table(id uuid, approval_id uuid)`. `approval_id` is null when the movement applied
  at once; otherwise it names the request that waits, which other staff decide with `approval_decide` (or the
  requester takes back with `approval_withdraw`). The decision re-checks the subject; if it changed meanwhile, the
  request ends `stale` with the failed check's hint in `stale_reason`, and nothing moves.
- **Edits carry a version.** A stale `p_version` is `RD409 version_conflict`; read again and retry.
- **Who reads.** A tenant's billing (`account_get`, the invoice reads): a member with `billing_manage`, or staff
  with `customers_view` (`billing.assert_billing_reader`). Approvals and rules: staff holding an action's
  permission (`billing.approver_actions`). Another tenant's invoice is `RD404 invoice_not_found`, as with every
  object an actor may not see.
- **Package choice.** `subscription_change` stores what it promises (`kind` and `applies_on`) on the choice's
  row, and the run keeps it: an upgrade cuts at the next mark, anything else waits for the next period start.
  While the run has yet to decide the account's next boundary, or has already decided one after the choice's
  instant, it is `RD409 boundary_pending`: retry in a few minutes.
- **The jobs set aside, never stop.** An account a worker job cannot process gets a `billing.account_errors` row
  per job (`account_issue`, `account_remind` and, since 0036, `account_verify` as `set_aside_list` kinds), a
  collection payment a
  `billing.intake_errors` row (`payment`); both retry on their own, and staff see and clear them with
  `set_aside_list` and `set_aside_clear`.
- **Feature gates.** `billing.feature_enabled` now has its real body (section "Internal functions"); the package
  gates of 2026-10-27 read it unchanged.

Changed by 0034 elsewhere, signatures unchanged unless said: `payments.job_process_inbox` returns `collected` and
`mismatched` at the end; `payments.inbox_append` takes `daraja_billing`; `payments.mark_reversed` accepts a
`collection` payment; `fleet.vehicle_set_payment_target` raises `RD409 shortcode_reserved` (their sections say
how). `payments.payments.state` gains `collection` and `source` gains `daraja_billing`; a collection's amount is
bounded only by the column, not by the fare ceiling.

### Composite types (0034)

| Type | Attributes |
|---|---|
| `core.collection_shortcode_t` | `shortcode text, kind text, label text, advertised boolean, added_by uuid, added_at timestamptz, retire_asked_by uuid, retire_asked_at timestamptz, retire_approved_by uuid, retired_at timestamptz, version integer, advertise_asked_by uuid, advertise_asked_at timestamptz, advertise_approved_by uuid, advertised_at timestamptz` |
| `billing.account_t` | `tenant_id uuid, account_no text, trial_ends_on date, period_id uuid, period_kind text, period_starts_on date, period_ends_on date, next_mark_on date, next_starts_on date, package_now text, package_next text, applies_on date, price_cents integer, next_price_cents integer, credit_cents bigint, restricted_since timestamptz, restricted_for uuid, version integer` |
| `billing.allocation_t` | `id bigint, receipt_id uuid, invoice_id uuid, amount_cents bigint, reason text, created_at timestamptz` |
| `billing.approval_rule_t` | `action text, label text, moves_money boolean, permission text, approvals_needed integer, above_cents bigint, delay interval, from_at timestamptz, set_by uuid, next_approvals_needed integer, next_above_cents bigint, next_delay interval, next_from_at timestamptz, version integer` |
| `billing.approval_t` | `id uuid, action text, tenant_id uuid, amount_cents bigint, subject text, ref_id uuid, payload jsonb, requested_by uuid, requested_at timestamptz, needed integer, approvals integer, state text, stale_reason text, decided_at timestamptz, version integer` |
| `billing.credit_note_t` | `id uuid, invoice_id uuid, amount_cents bigint, reason text, created_by uuid, created_at timestamptz` |
| `billing.invoice_line_t` | `invoice_id uuid, vehicle_id uuid, plate text, period_id uuid, kind text, package_code text, from_on date, to_on date, amount_cents bigint` |
| `billing.invoice_t` | `id uuid, tenant_id uuid, period_id uuid, boundary_on date, number text, status text, issued_at timestamptz, due_on date, clock_on date, total_cents bigint, credited_cents bigint, paid_cents bigint, reminded_step integer, version integer, last_extended_at timestamptz` |
| `billing.mpesa_day_t` | `trans_id text, amount_cents bigint, trans_time timestamptz, shortcode text, receipt_id uuid, state text, hold_reason text, tenant_id uuid, account_ref text, payer_masked text` |
| `billing.package_t` | `code text, name text, rank integer, sort_order integer, active boolean, price_cents integer, period_days integer, due_days integer, terms_from timestamptz, next_price_cents integer, next_period_days integer, next_due_days integer, next_from timestamptz, features text[], version integer` |
| `billing.preview_line_t` | `tenant_id uuid, boundary_on date, vehicle_id uuid, plate text, kind text, package_code text, from_on date, to_on date, amount_cents bigint` |
| `billing.receipt_t` | `id uuid, tenant_id uuid, method text, payment_id uuid, reference text, account_ref text, amount_cents bigint, allocated_cents bigint, refunded_cents bigint, paid_at timestamptz, received_at timestamptz, state text, hold_reason text, verified_by text, verified_at timestamptz, recorded_by uuid, note text, shortcode text, payer_masked text, version integer` |
| `billing.reconciliation_t` | `day date, receipts integer, amount_cents bigint, statement_receipts integer, statement_amount_cents bigint, diff_receipts integer, diff_cents bigint` |
| `billing.set_aside_t` | `kind text, ref text, sqlstate text, hint text, attempts integer, first_at timestamptz, retry_at timestamptz` |
| `billing.settings_t` | `trial_days integer, reminder_days integer[], pause_after_days integer, reminder_at time, mark_days integer, flag_bound_cents bigint, new_lookback_days integer, issue_settle interval, verify_mpesa boolean, billing_from timestamptz, version integer` |
| `billing.tenant_price_t` | `package_code text, price_cents integer, reason text, from_at timestamptz, set_by uuid, set_at timestamptz, in_force boolean` |

### Role `rada_api` (0034)

#### `billing.approval_decide(p_actor uuid, p_approval uuid, p_approve boolean, p_reason text, p_version integer) returns billing.approval_t`
One staff member's vote on a request that waits, and its end once the vote decides it. Errors: RD403 (through `billing.approver_actions`), permission_denied (the bootstrap actor, or the action's permission not held), staff_untrusted (an account in its first 72 hours, `identity.staff_trusted`), same_approver (the requester); RD400 reason_invalid; RD404 approval_not_found; RD409 approval_state (not waiting, or a second vote by the same person), version_conflict. (`procs/billing/042_approval_decide.sql`)

#### `billing.approval_withdraw(p_actor uuid, p_approval uuid, p_reason text, p_version integer) returns billing.approval_t`
The requester takes back a request that waits. Errors: RD403 (through `billing.approver_actions`), not_requester; RD400 reason_invalid; RD404 approval_not_found; RD409 approval_state (not waiting), version_conflict. (`procs/billing/043_approval_withdraw.sql`)

#### `billing.approval_rule_set(p_actor uuid, p_action text, p_approvals_needed integer, p_above_cents bigint, p_delay interval, p_reason text, p_version integer) returns table(id uuid, approval_id uuid)`
Ask to change an action's approval rule; it is itself the approvable action approval_rule. Errors: RD403 (through `identity.assert_staff`); RD400 reason_invalid, action_unknown, rule_invalid (also, since 0036, a count below the action's floor, approval_actions.min_needed); RD409 version_conflict, approval_state (a lowering while another waits to take effect), approvers_unavailable (the new count leaves a requester of the action without enough deciders), and those of billing.movement_open. (`procs/billing/045_approval_rule_set.sql`)

#### `billing.credit_note_create(p_actor uuid, p_invoice uuid, p_amount_cents bigint, p_reason text) returns table(id uuid, approval_id uuid)`
Correct an invoice by crediting part or all of it, under the approval rule for credit_note. Errors: RD403 (through `identity.assert_staff`); RD400 reason_invalid, amount_invalid; RD404 invoice_not_found; RD409 credit_too_large, and those of billing.movement_open (same_approver, approval_state, approvers_unavailable). (`procs/billing/048_credit_note_create.sql`)

#### `billing.subscription_change(p_actor uuid, p_tenant uuid, p_package text, p_version integer) returns table(applies_on date, version integer)`
A tenant's owner, or staff, choose the package the tenant is billed on (Q6, Q14, L2, L3). Returns applies_on and the account's new version. applies_on is billing.change_applies_on's promise: today while no billable period holds now (a trial, a skip, or before the first period), the next mark for an upgrade, otherwise the next period start (3.6). Errors: RD403 (through `identity.actor_kind`, `identity.assert_staff` or `tenancy.assert_member`); RD404 account_not_found (before the account opens), package_not_found (unknown or inactive); RD409 package_not_ready (no terms in force now, PM-3), version_conflict, boundary_pending (from billing.change_applies_on: the run has yet to decide the account's next boundary). (`procs/billing/070_subscription_change.sql`)

#### `billing.invoice_extend(p_actor uuid, p_invoice uuid, p_due_on date, p_reason text, p_version integer) returns billing.invoice_t`
Staff move an open invoice's due date later (the user's decision: one person, audited with the reason, and shown by the invoice_extended_7d check). Returns the invoice as it now stands. Errors: RD403 (through `identity.assert_staff`); RD400 reason_invalid, day_invalid; RD404 invoice_not_found; RD409 invoice_paid, version_conflict. (`procs/billing/072_invoice_extend.sql`)

#### `billing.preview_next(p_actor uuid, p_from date, p_to date, p_after_boundary_on date default null, p_after_tenant uuid default null, p_limit integer default 50) returns setof billing.preview_line_t`
The lines each account would be issued at its next boundary, for boundaries in a range of days, before the run issues them (3.1, 3.6): the runbook's check before a busy day, and the panel's view of an edit. Returns every line of up to p_limit accounts that have lines, by boundary, then tenant, then billing.lines_for's own order. Errors: RD403 (through `identity.assert_staff`); RD400 range_invalid, cursor_invalid, limit_invalid. (`procs/billing/074_preview_next.sql`)

#### `billing.receipt_record(p_actor uuid, p_tenant uuid, p_method text, p_reference text, p_amount_cents bigint, p_paid_on date, p_note text) returns table(id uuid, approval_id uuid)`
Record cash or a bank transfer that finance received for a tenant (section 5.4). Errors: RD403 (through `identity.assert_staff`); RD400 method_invalid, reference_invalid, amount_invalid, day_invalid, note_invalid, and action_unknown from billing.movement_open; RD404 account_not_found; RD409 receipt_exists, and approval_state, approvers_unavailable from billing.movement_open. (`procs/billing/130_receipt_record.sql`)

#### `billing.collection_record(p_actor uuid, p_shortcode text, p_trans_id text, p_amount_cents bigint, p_trans_time timestamptz, p_account_ref text, p_reason text) returns table(id uuid, approval_id uuid)`
Record M-Pesa money that reached one of Rada's shortcodes but whose confirmation never arrived, from the paybill statement (section 5.10). Errors: RD403 (through `identity.assert_staff`); RD400 trans_id_invalid, amount_invalid, time_invalid, reference_invalid, reason_invalid, and action_unknown from billing.movement_open; RD409 shortcode_unlisted, receipt_exists, and approval_state, approvers_unavailable from billing.movement_open. (`procs/billing/132_collection_record.sql`)

#### `billing.receipt_assign(p_actor uuid, p_receipt uuid, p_tenant uuid, p_version integer) returns table(id uuid, approval_id uuid)`
Give a held receipt to the tenant whose money it is, after finance has checked. Errors: RD403 (through `identity.assert_staff`); RD404 receipt_not_found, account_not_found; RD409 version_conflict, receipt_state (billing.receipt_refusal: not held, held unverified_failed, or nothing left after refunds), and RD403 same_approver, RD409 approval_state, approvers_unavailable, RD400 action_unknown from billing.movement_open. (`procs/billing/134_receipt_assign.sql`)

#### `billing.receipt_reassign(p_actor uuid, p_receipt uuid, p_tenant uuid, p_reason text, p_version integer) returns table(id uuid, approval_id uuid)`
Move an active receipt to the tenant whose money it really is (section 5.8). Errors: RD403 (through `identity.assert_staff`); RD400 reason_invalid; RD404 receipt_not_found, account_not_found; RD409 version_conflict, receipt_state (billing.receipt_refusal: not active, already that tenant's, or nothing left after refunds), and RD403 same_approver, RD409 approval_state, approvers_unavailable, RD400 action_unknown from billing.movement_open. (`procs/billing/136_receipt_reassign.sql`)

#### `billing.refund_record(p_actor uuid, p_receipt uuid, p_amount_cents bigint, p_mpesa_reference text) returns table(id uuid, approval_id uuid)`
Record money finance returned to the payer through the M-Pesa portal (section 5.6). Errors: RD403 (through `identity.assert_staff`); RD400 amount_invalid, reference_invalid; RD404 receipt_not_found; RD409 receipt_state (pending or reversed), refund_too_large, refund_exists, and RD403 same_approver, RD409 approval_state, approvers_unavailable, RD400 action_unknown from billing.movement_open. (`procs/billing/138_refund_record.sql`)

#### `billing.mpesa_receipts_for_day(p_actor uuid, p_day date, p_after_trans_id text default null, p_limit integer default 500) returns setof billing.mpesa_day_t`
One Nairobi day of Rada's M-Pesa money, by TransID, for finance to compare with the paybill statement line by line (section 5.9). Errors: RD403 (through `identity.assert_staff`); RD400 day_invalid, limit_invalid. (`procs/billing/140_mpesa_receipts_for_day.sql`)

#### `billing.reconciliation_record(p_actor uuid, p_day date, p_statement_receipts integer, p_statement_amount_cents bigint, p_note text) returns billing.reconciliation_t`
Record finance's daily check of the M-Pesa money against the paybill statement (section 5.9). Errors: RD403 (through `identity.assert_staff`); RD400 day_invalid, amount_invalid, note_invalid. (`procs/billing/141_reconciliation_record.sql`)

#### `billing.receipts_held_list(p_actor uuid, p_after_received_at timestamptz default null, p_after_id uuid default null, p_limit integer default 50) returns setof billing.receipt_t`
The receipts held for staff, oldest first, for finance to assign or refund. Errors: RD403 (through `identity.assert_staff`); RD400 limit_invalid. (`procs/billing/142_receipts_held_list.sql`)

#### `billing.features_for(p_actor uuid, p_tenant uuid) returns text[]`
The feature keys a tenant's package gives it now, so the app can hide what the procedures would refuse anyway. Errors: RD403 (through `tenancy.assert_member`). (`procs/billing/156_features_for.sql`)

#### `billing.packages_list(p_actor uuid) returns setof billing.package_t`
The packages, for the app's package choice and the staff panel. Errors: RD403 actor_unknown, actor_disabled (identity.actor_kind). (`procs/billing/157_packages_list.sql`)

#### `billing.account_get(p_actor uuid, p_tenant uuid) returns billing.account_t`
A tenant's billing account: its number, the period now, the package and price now and from the next period, its credit and any pause. Errors: RD403 (through `billing.assert_billing_reader`); RD404 account_not_found before the account opens (D5). (`procs/billing/158_account_get.sql`)

#### `billing.invoices_list(p_actor uuid, p_tenant uuid, p_before_boundary_on date default null, p_limit integer default 24) returns setof billing.invoice_t`
A tenant's invoices, newest boundary first, a page at a time. Errors: RD403 (through `billing.assert_billing_reader`); RD400 limit_invalid. (`procs/billing/159_invoices_list.sql`)

#### `billing.invoice_get(p_actor uuid, p_tenant uuid, p_invoice uuid) returns billing.invoice_t`
One invoice of a tenant. Its lines, allocations and credit notes are the three reads beside it. Errors: RD403 (through `billing.assert_billing_reader`); RD404 invoice_not_found, also for another tenant's invoice. (`procs/billing/160_invoice_get.sql`)

#### `billing.invoice_lines(p_actor uuid, p_tenant uuid, p_invoice uuid) returns setof billing.invoice_line_t`
An invoice's lines, one per vehicle per period billed, by plate. Errors: RD403 (through `billing.assert_billing_reader`); RD404 invoice_not_found, also for another tenant's invoice. (`procs/billing/161_invoice_lines.sql`)

#### `billing.invoice_allocations(p_actor uuid, p_tenant uuid, p_invoice uuid) returns setof billing.allocation_t`
The money applied to an invoice and released from it, in the order it moved. Errors: RD403 (through `billing.assert_billing_reader`); RD404 invoice_not_found, also for another tenant's invoice. (`procs/billing/162_invoice_allocations.sql`)

#### `billing.invoice_credit_notes(p_actor uuid, p_tenant uuid, p_invoice uuid) returns setof billing.credit_note_t`
The credit notes on an invoice, oldest first. Errors: RD403 (through `billing.assert_billing_reader`); RD404 invoice_not_found, also for another tenant's invoice. (`procs/billing/163_invoice_credit_notes.sql`)

#### `billing.tenant_prices_list(p_actor uuid, p_tenant uuid) returns setof billing.tenant_price_t`
A tenant's staff prices: per package, the override in force now and every later one, cleared ones included (D3). Errors: RD403 (through `identity.assert_staff`). (`procs/billing/164_tenant_prices_list.sql`)

#### `billing.settings_get(p_actor uuid) returns billing.settings_t`
The enforcement numbers and their version, which settings_set, verify_mpesa_set and billing_from_set all take (D1). Errors: RD403 (through `identity.assert_staff`). (`procs/billing/165_settings_get.sql`)

#### `billing.approval_rules_list(p_actor uuid) returns setof billing.approval_rule_t`
Each approvable action with its rule in force now and the one lowering waiting to take effect, if any. Errors: RD403 (through `billing.approver_actions`). (`procs/billing/166_approval_rules_list.sql`)

#### `billing.approvals_list(p_actor uuid, p_state text default 'pending', p_after_requested_at timestamptz default null, p_after_id uuid default null, p_limit integer default 50) returns setof billing.approval_t`
Staff movements in one state, oldest first, a page at a time. Errors: RD403 (through `billing.approver_actions`); RD400 filter_invalid (an unknown state), limit_invalid. (`procs/billing/167_approvals_list.sql`)

#### `billing.set_aside_list(p_actor uuid, p_after_kind text default null, p_after_ref text default null, p_limit integer default 50) returns setof billing.set_aside_t`
What the billing jobs set aside: accounts (billing.account_errors) and collection payments (billing.intake_errors), with the code and hint, the attempts and when the next retry is due (security's R2). Errors: RD403 (through `identity.assert_staff`); RD400 filter_invalid (an unknown kind, a ref that is not a uuid, or one of the pair alone), limit_invalid. Kinds: account_issue, account_remind, account_verify (0036) and payment. (`procs/billing/168_set_aside_list.sql`)

#### `billing.package_upsert(p_actor uuid, p_code text, p_name text, p_rank integer, p_sort_order integer, p_active boolean, p_version integer default null) returns billing.package_t`
Staff create a package, or change one's name, display order and whether it is offered. Errors: RD403 (through `identity.assert_staff`), billing_immutable (a different rank on update, from the table's guard); RD400 code_invalid, name_invalid, rank_invalid, sort_order_invalid, active_invalid; RD404 package_not_found (a version for a code that does not exist); RD409 version_conflict (a stale version, or a create for a code that exists), rank_in_use, package_required (deactivating basic or standard). (`procs/billing/170_package_upsert.sql`)

#### `billing.package_terms_set(p_actor uuid, p_code text, p_price_cents integer, p_period_days integer, p_due_days integer, p_from_at timestamptz default null) returns timestamptz`
Staff set a package's price per vehicle per period, its period length and its due days, from an instant. Errors: RD403 (through `identity.assert_staff`); RD400 from_invalid, amount_invalid, period_invalid; RD404 package_not_found; RD409 from_taken (other terms already start at that instant). (`procs/billing/171_package_terms_set.sql`)

#### `billing.package_feature_set(p_actor uuid, p_code text, p_feature text, p_on boolean) returns void`
Staff switch one feature key on or off for a package. Errors: RD403 (through `identity.assert_staff`); RD400 active_invalid (p_on null), feature_unknown; RD404 package_not_found. (`procs/billing/172_package_feature_set.sql`)

#### `billing.tenant_price_set(p_actor uuid, p_tenant uuid, p_package text, p_price_cents integer, p_reason text, p_from_at timestamptz default null) returns timestamptz`
Staff set one tenant's own price on one package from an instant, or clear it (Q10, D3). Errors: RD403 (through `identity.assert_staff`); RD400 from_invalid, amount_invalid, reason_invalid; RD404 tenant_not_found, package_not_found; RD409 from_taken (another price for that package starts at that instant). (`procs/billing/173_tenant_price_set.sql`)

#### `billing.settings_set(p_actor uuid, p_trial_days integer, p_reminder_days integer[], p_pause_after_days integer, p_reminder_at time, p_mark_days integer, p_flag_bound_cents bigint, p_new_lookback_days integer, p_version integer) returns integer`
Staff set the enforcement numbers, all of them at once. Errors: RD403 (through `identity.assert_staff`); RD400 settings_invalid; RD409 version_conflict. (`procs/billing/174_settings_set.sql`)

#### `billing.verify_mpesa_set(p_actor uuid, p_on boolean, p_reason text, p_version integer) returns integer`
Staff switch the verification of M-Pesa money on or off (SEC-03). Errors: RD403 (through `identity.assert_staff`); RD400 active_invalid (p_on null), reason_invalid; RD409 version_conflict. (`procs/billing/175_verify_mpesa_set.sql`)

#### `billing.billing_from_set(p_actor uuid, p_at timestamptz, p_reason text, p_version integer) returns integer`
Staff set the instant billing starts (PM-1): no account opens before it. Errors: RD403 (through `identity.assert_staff`); RD400 from_invalid, reason_invalid; RD409 version_conflict, billing_started (from the settings guard: the stored start is within issue_settle of now, or past, SEC-17). (`procs/billing/176_billing_from_set.sql`)

#### `billing.set_aside_clear(p_actor uuid, p_kind text, p_ref text) returns void`
Staff retry a set-aside account or collection payment now, after a fix. Kinds as set_aside_list shows them: account_issue, account_remind, account_verify (0036) and payment; an account's rows are cleared together, whichever is named. Errors: RD403 (through `identity.assert_staff`); RD400 kind_invalid, ref_invalid. (`procs/billing/177_set_aside_clear.sql`)

#### `core.collection_shortcode_add(p_actor uuid, p_shortcode text, p_kind text, p_label text) returns core.collection_shortcode_t`
List one of Rada's own paybills or tills, so money paid to it is billing's. Errors: RD403 (through `identity.assert_staff`); RD400 shortcode_invalid, kind_invalid, label_invalid; RD409 shortcode_listed (listed before with another kind or label, or retired), shortcode_in_use. (`procs/core/082_collection_shortcode_add.sql`)

#### `core.collection_shortcode_set_advertised(p_actor uuid, p_shortcode text, p_advertised boolean, p_version integer) returns core.collection_shortcode_t`
Ask for a paybill to become the one billing SMS tell tenants to pay into, or withdraw (the advertisement, or your own ask). Errors: RD403 (through `identity.assert_staff`), permission_denied (the setup account asks nothing), staff_untrusted (an account in its first 72 hours, `identity.staff_trusted`), on an ask; RD404 shortcode_not_found; RD400 state_invalid (null p_advertised); RD409 version_conflict, shortcode_not_advertisable (a till, retired, or with a retirement asked), shortcode_unproven (no confirmation from Safaricom has reached it yet), advertise_asked (someone else's ask is waiting; they withdraw it or another person refuses it). (`procs/core/083_collection_shortcode_set_advertised.sql`)

#### `core.collection_shortcode_retire(p_actor uuid, p_shortcode text, p_ask boolean, p_reason text, p_version integer) returns core.collection_shortcode_t`
Ask for one of Rada's shortcodes to stop being billing's, or withdraw the ask. Errors: RD403 (through `identity.assert_staff`), permission_denied (the setup account asks nothing), staff_untrusted (an account in its first 72 hours, `identity.staff_trusted`), on an ask; RD404 shortcode_not_found; RD400 state_invalid, reason_invalid; RD409 version_conflict, shortcode_retired, shortcode_advertised (advertise another paybill first), retire_asked (someone else has asked). (`procs/core/084_collection_shortcode_retire.sql`)

#### `core.collection_shortcode_retire_approve(p_actor uuid, p_shortcode text, p_approve boolean, p_reason text, p_version integer) returns core.collection_shortcode_t`
A second staff member retires an asked shortcode, or refuses the ask. Errors: RD403 (through `identity.assert_staff`), same_approver, permission_denied (the setup account never decides), staff_untrusted (an account in its first 72 hours, `identity.staff_trusted`); RD404 shortcode_not_found; RD400 state_invalid, reason_invalid; RD409 version_conflict, retire_not_asked, shortcode_retired (refusing a retired one). (`procs/core/085_collection_shortcode_retire_approve.sql`)

#### `core.collection_shortcode_advertise_approve(p_actor uuid, p_shortcode text, p_approve boolean, p_reason text, p_version integer) returns core.collection_shortcode_t`
A second staff member makes an asked paybill the advertised one, or refuses the ask. Errors: RD403 (through `identity.assert_staff`), same_approver, permission_denied (the setup account never decides), staff_untrusted (an account in its first 72 hours, `identity.staff_trusted`); RD404 shortcode_not_found; RD400 state_invalid, reason_invalid; RD409 version_conflict, advertise_not_asked, shortcode_not_advertisable (retired, or a retirement asked since), shortcode_unproven. (`procs/core/087_collection_shortcode_advertise_approve.sql`)

### Role `rada_worker` (0034)

#### `billing.job_issue_invoices(p_limit integer default 50, p_as_of timestamptz default now()) returns table(opened integer, decided integer, issued integer, set_aside integer)`
Open each newly tracking tenant's account with its trial, then decide each due account's next boundary, a period start or a mark inside a long period (sections 3, 6.1). Errors: RD400 limit_invalid, as_of_invalid; RD409 paybill_unset (a boundary is due and no paybill is advertised, so nothing is issued without a way to pay); RD409 account_no_taken (twenty draws found no free account number). (`procs/billing/050_job_issue_invoices.sql`)

#### `billing.job_invoice_reminders(p_limit integer default 50, p_as_of timestamptz default now()) returns table(taken integer, reminded integer, paused integer, set_aside integer)`
Send each due account its latest reminder step, and pause it once an invoice is past grace and Rada's money has drained (section 6.3). Errors: RD400 limit_invalid, as_of_invalid; RD409 paybill_unset (an account is due and no paybill is advertised, so nothing is sent or paused without a way to pay). (`procs/billing/060_job_invoice_reminders.sql`)

#### `billing.job_invariants() returns table(check_name text, failing integer)`
What must hold of billing's figures and of the work that moves them, as a gauge. Returns the same 36 rows in the same order, each with how many things fail its check (0 when it holds). The names are metric labels, in the worker's constant and in ops' alert rules, so a rename goes to both in one batch. Errors: nothing. It writes nothing, and reads every tenant under bypass in one snapshot. Checks (section 6.4), and what one failing counts: undecided_after_0600      an account whose next boundary (mark or period start) reached 06:00 on its day undecided, or a tenant with billing started and a link for 6 hours and still no account. period_chain_broken       a tenant whose periods leave a gap or overlap, whose next start is not its last period's end, or whose block_from or next_mark_on does not fit its tail: a billable tail's block starts at its start or at a mark reached while the tenant was active, its next mark is one of its marks, and every mark between the two was passed while the tenant was not active (section 3.6). Any other tail has neither. paid_mismatch             an invoice whose paid_cents is not the sum of its allocations. net_mismatch              an invoice whose total is not the sum of its lines. receipt_overallocated     a receipt whose allocated_cents or refunded_cents (pending and applied refunds) is not the sum of its rows, or whose rows sum above its amount. allocation_misplaced      a receipt with a (receipt, invoice) pair whose net is negative, or non-zero while the receipt is not active or belongs to another tenant. receipt_held_1d           a receipt held, and received more than a day ago, while 6 of its 7 days to be refunded are still left. collection_unreceipted_5m a collection payment with no receipt 5 minutes after it was stored. collection_duplicate_mismatch  a collection payment with an accepted inbox row of its TransID, not its own, whose amount or shortcode differs (compared as jsonb, so a malformed body cannot fail the check): while its receipt is missing, pending, unverified or held, otherwise for 7 days after that row arrived. set_aside                 an account or a collection payment a job set aside. pause_blocked_1h          an unrestricted account whose earliest pause instant (billing.pause_at) is 90 minutes past, 30 minutes after it may first apply plus an hour, while billing.intake_drained does not hold at it. action_overdue_1h         an account whose next_action_at is more than an hour past. link_unbilled             a vehicle linked at a decided boundary of a billable period priced above 0 (its start, or a mark at which the tenant was active) with no line for that period. Boundaries on the last 7 days, or of a period decided in them; an older one cannot be billed now anyway. receipt_unverified_1h     a receipt unverified, and received more than an hour ago. mpesa_unreconciled_48h    a Nairobi day with M-Pesa receipts, ended more than 48 hours ago, with no reconciliation. approval_pending_1d       a request pending for more than a day. solo_over_bound_1d        a staff member's movements applied with no other approver, for one tenant on one Nairobi day (today or yesterday, so a late evening is still seen), above flag_bound_cents. solo_over_bound_7d        a staff member's such movements over the last 7 days, all tenants, above 4 times it. cut_credit_mismatch       an invoice whose period_cut notes differ from section 3.6's floor over its lines for a cut period, capped at its total less the notes written before the cut. issued_past_due           an invoice issued in the last 7 days after its own due date. skip_short_2d             a skip of at most 2 days, after a billable period and followed by another, ended in the last 7 days. price_below_terms_7d      a tenant price set in the last 7 days below its package's terms price in force at its from_at (the user's decision: a cut stays solo and only shows here). price_below_terms_1h      the same, set in the last hour. invoice_extended_7d       an invoice whose due date staff moved later in the last 7 days, by the stamp its guard keeps (the user's decision: invoice_extend only shows here). Twice in 7 days counts once. invoice_extended_1h       the same, moved in the last hour. paybill_advertised_7d     a change to the paybill that billing SMS name, advertised or withdrawn, in the last 7 days: each core.collection_shortcode_advertised audit event, written as the change applies (SEC-39). An ask has its own event and does not count. paybill_advertised_1h     the same, in the last hour. terms_lowered_7d          a package's terms set in the last 7 days whose daily price, its price over its period days, is below the terms in force just before their from_at: a cut, or the same price over a longer period. A new package's first terms count whatever their price, since they have nothing before them and the package can carry any keys. The seed's terms never count. (The user's decision on SEC-41: lowering a price stays solo and only shows here.) terms_lowered_1h          the same, set in the last hour. features_added_7d         a key added to a package in the last 7 days: each billing.package_feature_set audit event with "on": true, written only when the key was not there. An addition applies at once to every tenant on the package, so it lowers the price of that key. A removal does not count, and the seed's keys have no event. (Alert only, as for terms_lowered_7d.) features_added_1h         the same, in the last hour. The five _1h rows exist because an alert is these levers' only control: ops pages on paybill_advertised_1h, notifies on the other four and shows the _7d rows on the dashboard, since a 7-day count stays flat when a new change lands as an old one leaves its window. statement_unmatched_1h    a paying statement line (billing.statement_pays) pulled more than an hour ago with no collection payment of its TransID: a confirmation that never arrived. It reads only the lines not yet matched (statement_lines_unmatched), and checks each again. statement_conflict        a statement line a later pull disagreed with, in the last 7 days. statement_pull_late_30m   a paybill billing.pull_window lists whose pulled-through mark (with none, its listing) is more than 30 minutes old: the Pull loop has stalled, so no M-Pesa receipt is verified. 0 while verify_mpesa is off, and measured from no earlier than its last switch on (the billing.verify_mpesa_set audit, old false and new true), so stale marks get their 30 minutes. Ops pages on it. receipt_off_over_ceiling_7d  an M-Pesa receipt made active while verification was off (verified_by off) for more than a confirmation can claim, in the last 7 days. 50,000,000 cents is the adapter's default ceiling, so only a staff entry gets there, and only the statement proves it. Finance checks each against the portal statement. The predicate is receipts_off_over_ceiling's, word for word. receipt_off_over_ceiling_1h  the same, in the last hour. Alert only, as for the five _1h rows above: ops notifies on this row and shows the _7d row on the dashboard. (`procs/billing/090_job_invariants.sql`)

#### `billing.job_apply_receipts(p_limit integer default 50) returns table(receipted integer, unwound integer, set_aside integer)`
Turn each new collection payment into a receipt, and unwind the receipt of each one reversed since, one payment at a time (section 6.2). Errors: RD400 limit_invalid. (`procs/billing/120_job_apply_receipts.sql`)

### Internal (0034; no process role may execute these)

- `billing.feature_enabled(p_tenant uuid, p_feature text) returns boolean`: Whether a tenant's package gives it a feature right now
- `billing.terms_for(p_tenant uuid, p_package text, p_b date) returns table(package_code text, unit_price_cents integer, period_days integer, due_days integer, mark_days integer, features text[])`: The terms a period of a package starting on a day would freeze for a tenant
- `billing.is_upgrade(p_tenant uuid, p_tail billing.periods, p_package text, p_on date) returns boolean`: Whether a package chosen over a billable tail period is an upgrade on a day, which a mark acts on by cutting the tail (3.6, L2); anything else waits for the next period start (L3)
- `billing.cut_due(p_tenant uuid, p_mark date) returns boolean`: Whether the run cuts a tenant's tail period at a mark, for an upgrade (3.6, L2, L3)
- `billing.period_at(p_tenant uuid, p_at timestamptz) returns table(period_id uuid, kind text, starts_on date, ends_on date)`: The decided period holding a tenant's Nairobi day of an instant
- `billing.subscription_at(p_tenant uuid, p_at timestamptz) returns text`: The package a tenant had chosen by an instant
- `billing.period_terms(p_tenant uuid, p_b date) returns table(package_code text, unit_price_cents integer, period_days integer, due_days integer, mark_days integer, features text[])`: The terms a period starting on a day would freeze
- `billing.block_joiners(p_tenant uuid, p_from date, p_to date) returns table(vehicle_id uuid)`: The vehicles that joined a tenant inside a block and are not new
- `billing.lines_for(p_tenant uuid, p_boundary date) returns setof billing.preview_line_t`: The lines a tenant's next boundary would bill, computed from history
- `billing.pause_at(p_clock_on date) returns timestamptz`: The instant an open invoice's pause falls due
- `billing.step_at(p_due_on date, p_clock_on date, p_step integer) returns timestamptz`: The instant an invoice's reminder step falls due
- `billing.rule_at(p_action text, p_at timestamptz) returns billing.approval_rules`: The approval rule in force for an action at an instant
- `billing.package_at(p_tenant uuid, p_at timestamptz) returns text`: The package a tenant has at an instant
- `billing.approver_count(p_permission text, p_except uuid) returns integer`: How many people could decide a request that needs a permission
- `billing.allocation_add(p_receipt uuid, p_invoice uuid, p_tenant uuid, p_amount_cents bigint, p_reason text) returns void`: Move money between a receipt and an invoice, the one place their counters move
- `billing.account_settle(p_tenant uuid) returns void`: Apply a tenant's free money to its open invoices, then lift or keep its pause and set when the reminders job next has something to do for it
- `billing.credit_add(p_invoice uuid, p_tenant uuid, p_amount_cents bigint, p_reason text, p_by uuid) returns uuid`: Write a credit note on an invoice and release whatever it leaves overpaid
- `billing.movement_open(p_actor uuid, p_action text, p_tenant uuid, p_amount_cents bigint, p_subject text, p_ref uuid, p_payload jsonb default '{}') returns uuid`: Record a staff movement under its action's approval rule, and say whether it applies now. Since 0038 it refuses `RD403 staff_untrusted` when the requester's account is in its first 72 hours, solo or not, and counts only trusted staff as approvers. Since 0036 needed is never below the action's floor (`billing.approval_actions.min_needed`), whatever the rule, the day sum or a spoiled run say
- `billing.approval_apply(p_approval uuid, p_action text, p_approved boolean) returns text`: Carry out the end of a request through its action's own _apply
- `billing.rule_waiting(p_action text, p_at timestamptz) returns billing.approval_rules`: The lowering of an action's rule that waits to take effect after an instant
- `billing.approval_rule_apply(p_approval uuid, p_approved boolean) returns text`: Carry out the end of a rule change
- `billing.rule_lowers(p_from billing.approval_rules, p_approvals_needed integer, p_above_cents bigint, p_delay interval) returns boolean`: Whether a new rule lowers the one it replaces
- `billing.credit_note_apply(p_approval uuid, p_approved boolean) returns text`: Carry out the end of a credit note that waited
- `billing.owed_by(p_tenant uuid, p_day date) returns bigint`: What a tenant owes on its open invoices due on or before a day
- `billing.intake_drained(p_tenant uuid, p_at timestamptz) returns boolean`: Whether Rada's own money paid before an instant has reached a tenant's account
- `billing.accounts_lock(p_tenants uuid[]) returns void`: Take the billing accounts of the given tenants for update, in tenant_id order
- `billing.receipt_row(p_receipt uuid) returns billing.receipt_t`: One receipt as staff see it, with the shortcode and masked payer of its M-Pesa payment
- `billing.receipt_lock(p_receipt uuid, p_also uuid, p_version integer) returns billing.receipts`: Take a receipt for a change, after its account and any other account the change needs
- `billing.receipt_classify(p_payment uuid) returns table(tenant_id uuid, state text, hold_reason text, verified_by text)`: What a collection payment becomes as a receipt (section 5.2). Since 0036 its account text resolves through `billing.account_named`, the rule the staff verification of a statement line uses too
- `billing.receipt_take(p_payment uuid, p_recorded_by uuid default null) returns uuid`: The one place a collection payment becomes a receipt
- `billing.receipt_pending_decide(p_receipt uuid, p_approved boolean) returns text`: End the wait of a staff entry. Approved, it becomes what it would have been without a wait; otherwise it is kept as evidence, held (approval_rejected)
- `billing.receipt_entry_apply(p_approval uuid, p_action text, p_approved boolean) returns text`: Carry out the decision on a staff entry that waited (receipt_record or collection_record)
- `billing.receipt_release(p_receipt uuid, p_reason text) returns void`: Take back everything an active receipt has paid on invoices, newest invoice first
- `billing.receipt_refusal(p_row billing.receipts, p_action text, p_tenant uuid, p_amount_cents bigint) returns text`: Why a receipt cannot take a staff action now, or null when it can
- `billing.receipt_assign_to(p_receipt uuid, p_tenant uuid) returns void`: Give a held receipt to a tenant
- `billing.receipt_move(p_receipt uuid, p_tenant uuid) returns void`: Move an active receipt to another tenant (section 5.8)
- `billing.mpesa_day(p_day date) returns setof billing.mpesa_day_t`: Rada's side of one Nairobi day of M-Pesa money, by TransID (section 5.9)
- `billing.receipt_record_apply(p_approval uuid, p_approved boolean) returns text`: Carry out the decision on a cash or bank receipt that waited
- `billing.collection_record_apply(p_approval uuid, p_approved boolean) returns text`: Carry out the decision on a missed M-Pesa confirmation that staff recorded
- `billing.receipt_assign_apply(p_approval uuid, p_approved boolean) returns text`: Carry out an approved assignment of a held receipt
- `billing.receipt_reassign_apply(p_approval uuid, p_approved boolean) returns text`: Carry out an approved reassignment of an active receipt
- `billing.refund_apply(p_approval uuid, p_approved boolean) returns text`: Carry out the decision on a refund that waited
- `billing.assert_billing_reader(p_actor uuid, p_tenant uuid) returns void`: Require an actor who may read a tenant's billing, and set the RLS context for the calling procedure
- `billing.visible_invoice(p_actor uuid, p_tenant uuid, p_invoice uuid) returns billing.invoice_t`: One invoice of a tenant, for an actor who may read that tenant's billing, and the RLS context for the calling procedure
- `billing.package_row(p_code text) returns billing.package_t`: One package as the app and the panel show it: the terms in force now, the next terms scheduled, and its features
- `billing.approval_row(p_approval uuid) returns billing.approval_t`: One staff movement as the panel shows it, with the count of approving votes so far
- `billing.approver_actions(p_actor uuid) returns text[]`: The approvable actions a staff member may see, and the RLS context for the calling procedure
- `billing.invoice_row(p billing.invoices) returns billing.invoice_t`: One invoice row as the app and the panel show it
- `billing.change_applies_on(p_tenant uuid, p_package text, p_at timestamptz) returns table(kind text, applies_on date)`: What a package choice made at an instant promises, frozen on its row (3.6, L2, L3)
- `core.collection_shortcode_lock(p_shortcode text) returns void`: The one lock under which a number becomes Rada's or a vehicle's
- `core.collection_shortcode_row(p_shortcode text) returns core.collection_shortcode_t`: One listed shortcode as the API sees it
- `core.display_text(p_text text) returns text`: Text a payer or a device typed, made safe for a staff member to read
- `identity.bootstrap_actor() returns uuid`: The staff user migration 0004 seeds for radactl, a machine and never a person
- `identity.staff_trusted(p_user uuid, p_perm text) returns boolean` (migration 0038, SEC-42): whether a staff account counts as a person in a two-person rule: active, holding the permission, never the bootstrap actor, and 72 hours past `identity.users.trusted_from`. Never null. `trusted_from` restarts at creation, at a role change, at reactivation (trigger `users_trust_reset`) and when someone else sets the password or TOTP; each restart raises the security alert `staff_trust_reset`
- `tenancy.status_at(p_tenant uuid, p_at timestamptz) returns text`: A tenant's status at an instant, from its status history

## Reports (migration 0035, 2026-10-27)

Three `rada_api` reads over 1 to 3660 operating days ending on `p_to` (null is today; `RD400 range_invalid` for a
null or out-of-range length, a day after today or an infinite one). Each asserts membership with `fleet_view`
first, then the package (`RD403 feature_off`), so a stranger learns nothing of the package. Every vehicle read
honours the member's vehicle scope. Money columns are null, never 0, unless the member holds `payments_view` and
the package has `payments` (`payments.sees_money`); nothing else changes and the read is never refused for it.
Figures follow hesabu's rules: trips and expected takings are the day's paid runs (`trips.is_paid_run`), and the
takings are `payments.vehicle_day_takings`, the one money rule `hesabu` also reads. km is the odometer's
(IO 16, `trips.odometer_days`) on a vehicle-day with readings, else the sum of its trips' distances.
`cents_per_km` is `round(taken * 1000 / km_m)` half up, null under 1 km. Closed trips are read from
`trips.vehicle_days`, a per vehicle-day rollup a trigger on `trips.trips` keeps exact (checked by
`payments.job_invariants` as `vehicle_day_totals`), and a vehicle's live trip from `trips.trips`.

### `reports.first_days(p_actor uuid, p_tenant uuid) returns table(trips_from date, payments_from date, reports_from date)`
Member with `fleet_view`; no package needed, since it only says how far back a page can go. Always one row.
`trips_from` is the first operating day with a closed trip, `payments_from` the first with a payment or a cash
hand-in, and `reports_from` the first with either or an odometer reading; each null when there is none. A scoped
member's days come from their plates only. `payments_from` is null, and `reports_from` leaves money out, unless
`payments.sees_money`. `RD403` membership errors as `fleet_days`.

### `reports.day_summary(p_actor uuid, p_tenant uuid, p_day date default null) returns table(vehicle_id uuid, plate text, trips_done integer, trip_distance_m bigint, trip_duration_s bigint, km_m bigint, mpesa_linked boolean, mpesa_cents bigint)`
Member with `fleet_view` and the `reports` feature. The owner app's home screen: one operating day (null is today)
for each vehicle of `scope_vehicles`, by plate. `trips_done` counts the day's closed paid runs (`trips.is_paid_run`),
the count `vehicle_days.trips` gives, whether or not their money has arrived yet; `trip_distance_m` and `trip_duration_s` are those runs' own distance and
`ended_at - started_at`, so an average or per-trip figure divides like by like. `km_m` is everything the vehicle
drove that day, on a trip or not, `vehicle_days`' own figure. `mpesa_cents` is `vehicle_days`'
M-Pesa; `mpesa_linked` is true when a till or paybill was in force at any time in the day. Both are null unless
`payments.sees_money`. The fleet figure is the sum of the rows. `RD403 feature_off`, `RD400 range_invalid` and
`RD403` membership errors as `fleet_days`.

### `reports.fleet_days(p_actor uuid, p_tenant uuid, p_to date default null, p_days integer default 1) returns setof reports.fleet_day_t`
Member with `fleet_view`; package `reports`. One row per day of the range, zeros on a day with nothing. A day is
the sum of `reports.vehicle_days` over the same vehicles: the tenant's active vehicles plus any sold or retired
one with a trip in the range, or the member's scoped plates. `vehicles` counts those with any trip that day.
`km_source` is `mixed` when the vehicle-days disagree. `trip_km_m` is the distance of the day's closed paid runs
alone: `km_m` also counts the km driven between trips, so km per trip is `trip_km_m / trips`. Errors in order:
`actor_unknown`, `actor_disabled`, `not_a_member`, `tenant_inactive`, `permission_denied`, `feature_off`,
`range_invalid`.

### `reports.vehicle_days(p_actor uuid, p_tenant uuid, p_to date default null, p_days integer default 1, p_after_plate text default null, p_limit integer default 50) returns setof reports.vehicle_day_t`
Member with `fleet_view`; package `reports`. Up to `p_limit` vehicles (1 to 200, `RD400 limit_invalid`), keyset
on plate (`p_after_plate` is the previous page's last plate), each with one row per day of the range, idle days
as zeros, ordered by plate then day. A page holds at most 6200 rows, so `p_limit` times `p_days` over that is
`limit_invalid` too, one vehicle always allowed. Errors as `fleet_days`, then `limit_invalid`.

### `reports.export_rows(p_actor uuid, p_tenant uuid, p_to date default null, p_days integer default 1, p_after_started timestamptz default null, p_after_trip uuid default null, p_limit integer default 500) returns setof reports.export_row_t`
Member with `fleet_view` and `export` (else `RD403 permission_denied`); package `reports_csv`. One page of the
trips that started within the range's operating-day bounds, in scope, ordered by `(started_at, trip_id)`; the
cursor is the last row's pair, both or neither (`RD400 cursor_invalid`), and `p_limit` is 1 to 1000
(`limit_invalid`). Every call writes `reports.export` to the audit log with the range, the cursor, the limit and
the rows returned, a made-up cursor included; a page never leaves without its row. `payments` counts the trip's
matched and assigned payments. There is no phone, payer or reference column. The caller passes a fixed `p_to`
for every page of one export. Errors in order: `actor_unknown`, `actor_disabled`, `not_a_member`,
`tenant_inactive`, `permission_denied` (`fleet_view`), `feature_off`, `permission_denied` (`export`),
`range_invalid`, `cursor_invalid`, `limit_invalid`.

## Pull (migration 0036, 2026-10-27)

Rada keeps its own copy of its paybills' statements, read on its own authenticated call to Safaricom (Pull
Transactions), as the evidence that verifies an M-Pesa receipt. The design and its reasons are
`docs/specs/billing.md` sections 5.2 and 5.7; this section is the interface. Signatures are copied from the
built database, and each entry's text from its file's header.

Tables. Platform data with no tenant, reached only through the procedures: `billing.statement_lines`, one line per
TransID as it was first pulled (a later pull that disagrees sets `conflict_at` and never overwrites, `payment_id` is
set once the collection payment of its TransID exists, and no phone number or name is kept), and
`billing.statement_pulls`, each paybill's pulled-through mark, which only moves forward.

Rules every caller relies on:
- **`verify_mpesa` is the gate.** While `billing.settings.verify_mpesa` is off, `pull_window` returns no rows,
  `job_verify_receipts` decides nothing, and an M-Pesa receipt becomes active with `verified_by` `off`.
- **The 48 hours.** Pull keeps a paybill's transactions for 48 hours, so a range never starts more than 47 h 50 m
  back. An unverified receipt with no deciding line 48 hours after its `paid_at` is held `unverified_failed`.
- **Pages first, then the mark.** The worker stores each page of a range with `statement_record` as it comes, in
  any order, and calls `statement_pulled` with the range's `end_at` only after every page is stored. The next range
  starts from that mark less 10 minutes, so a pull that failed part way leaves no gap.
- **The kept why.** A receipt Pull fails keeps why on `billing.receipts.unverified_why` (`mismatch`, `reference`,
  `conflict`, `not_a_payment` or `no_line`), and the reason never changes once set. `verified_by` gains `staff`:
  a held `no_line` or `reference` receipt that a second person verified from the statement finance read
  (`receipt_verify`).
- **An approval floor.** `billing.approval_actions.min_needed` is an action's floor: `movement_open` never needs
  fewer approvals, and `approval_rule_set` refuses a rule below it. `receipt_verify` is the eighth approvable
  action, with floor 1.

Changed by 0036 elsewhere, signatures unchanged: `billing.job_invariants` returns 36 rows; `movement_open`,
`approval_rule_set` and `receipt_classify` (their entries say how); `billing.account_errors.job` gains `verify`, so
`set_aside_list` and `set_aside_clear` take the kind `account_verify`; `payments.payments` gains the check
`payments_collection_has_shortcode` (a collection payment always names its shortcode).

### Role `rada_api` (0036)

#### `billing.receipt_verify(p_actor uuid, p_receipt uuid, p_reason text, p_version integer) returns table(id uuid, approval_id uuid)`
Ask a second person to verify, from the statement finance read, a receipt Pull failed (sections 5.2 and 5.7). It always returns `(null, approval_id)`: the action's floor (`min_needed` 1) makes every request wait for another trusted person, whatever its rule. Errors: RD403 (through `identity.assert_staff`); RD400 reason_invalid; RD404 receipt_not_found; RD409 version_conflict, receipt_state (`billing.receipt_verify_check`: not held unverified_failed for no_line or reference, nothing left after refunds, its payment reversed, a line stored since for no_line, or a reference line conflicted or naming no account), and RD403 same_approver, staff_untrusted, RD409 approval_state, approvers_unavailable, RD400 action_unknown from billing.movement_open. (`procs/billing/113_receipt_verify.sql`)

#### `billing.statement_lines_for_day(p_actor uuid, p_day date, p_after_trans_id text default null, p_limit integer default 500) returns table(trans_id text, shortcode text, amount_cents bigint, trx_at timestamptz, bill_ref text, kind text, pays boolean, pulled_at timestamptz, conflict_at timestamptz, payment_id uuid)`
One Nairobi day of Rada's stored paybill statement, by TransID, for finance to compare with Rada's M-Pesa money (billing.mpesa_receipts_for_day) and to record a missed confirmation from (sections 5.9 and 5.10). Errors: RD403 (through `identity.assert_staff`); RD400 day_invalid, limit_invalid. (`procs/billing/149_statement_lines_for_day.sql`)

### Role `rada_worker` (0036)

#### `billing.pull_window(p_as_of timestamptz default now()) returns table(shortcode text, start_at timestamptz, end_at timestamptz)`
The time range the worker's Pull loop asks Safaricom for, per paybill (section 5.2). Errors: RD400 as_of_invalid. (`procs/billing/144_pull_window.sql`)

#### `billing.statement_record(p_shortcode text, p_lines jsonb) returns table(stored integer, seen integer, conflicting integer)`
Store one page of a paybill's statement, as pulled (section 5.2). Errors: RD404 shortcode_not_found (not a listed paybill); RD400 lines_invalid (anything else that is not a JSON array of at most 1,000 {trans_id, amount_cents, trx_at, bill_ref, kind}, or a trx_at more than 7 days from now(), by payments.trans_time_plausible). (`procs/billing/145_statement_record.sql`)

#### `billing.job_verify_receipts(p_limit integer default 50, p_as_of timestamptz default now()) returns table(verified integer, failed integer, set_aside integer)`
Decide each unverified M-Pesa receipt from the stored statement, or from its 48 hours running out (sections 5.2, 6.6). The worker runs it after each pull, and again while verified + failed + set_aside reaches p_limit. Errors: RD400 limit_invalid, as_of_invalid. (`procs/billing/146_job_verify_receipts.sql`)

#### `billing.statement_pulled(p_shortcode text, p_through timestamptz) returns timestamptz`
Mark a paybill's statement as stored whole up to the end of a range (section 5.2). Errors: RD400 as_of_invalid; RD404 shortcode_not_found (not a listed paybill). (`procs/billing/148_statement_pulled.sql`)

### Internal (0036; no process role may execute these)

- `billing.account_named(p_text text) returns uuid`: The tenant whose billing account a payer's account text names (section 5.2), or null
- `billing.receipt_verify_apply(p_approval uuid, p_approved boolean) returns text`: Carry out an approved staff verification of a receipt Pull failed
- `billing.receipt_verify_check(p_row billing.receipts, out refusal text, out target uuid) returns record`: Whether staff may verify a receipt Pull failed, and whose money it then is
- `billing.statement_pays(p_kind text) returns boolean`: Whether a statement line's transaction type is money paid into the paybill
- `billing.account_text(p_text text) returns text`: A payer's account text in the form both Daraja APIs are read into

## SMS wordings (migration 0041, 2026-10-30)

Every SMS Rada sends is staff-editable (the user's decision of 2026-10-29). The catalogue of keys, the placeholder
kinds and limits, the fixed clauses and the seed are code (`rada.adapters.sms.wording`): the route runs `validate`
before a write, and the reader sends the seed when a read fails, a row is missing or a stored text is refused.
`core.sms_wordings` holds the text in force for each of the 15 keys, `core.sms_wording_versions` every version
(the seed is version 1, with no author). A key is added by a migration, never by staff. Eleven keys are `guarded`:
the five `identity.*` keys (sign-in code, phone-change code, staff step-up code from migration 0044, invite,
old-number notice), the five `billing.*`
keys, which carry the M-Pesa payment instruction (security's W4), and `security.alert` (migration 0042), the
staff alert SMS, whose text would otherwise send staff to a fake panel. A key's row never lands before its
catalogue entry: the staff wording read fails on an uncatalogued row.

### `core.sms_wording_get(p_key text) returns table(text text, version integer)`
`rada_api` and `rada_worker`, at every send; no actor. No row for an unknown key.

### `core.sms_wordings_list(p_actor uuid) returns setof core.sms_wording_t`
Staff with `platform_settings`. `core.sms_wording_t` is `(key, text, version, guarded, updated_at, updated_by)`,
one row per key, by key. Not paged: the catalogue is small.

### `core.sms_wording_history(p_actor uuid, p_key text, p_before integer default null, p_limit integer default null) returns table(version integer, text text, updated_at timestamptz, updated_by uuid)`
Staff with `platform_settings`. Newest first; `p_before` is a version (the page holds the versions below it);
`p_limit` is clamped to 1..200, 50 when null. `RD404 wording_not_found` for an unknown key.

### `core.sms_wording_set(p_actor uuid, p_key text, p_text text, p_version integer) returns core.sms_wording_t`
Staff with `platform_settings`; the route's revert writes the seed through here. Order of checks: `RD403` from the
staff gate; `RD400 text_invalid` (null, empty, over 1000 characters); `RD404 wording_not_found`; the text in force
asked again returns the row and writes nothing, whatever the version (a retried save is safe); a `guarded` key
by an account in its first 72 hours, or by the setup account, `RD403 staff_untrusted` (`identity.staff_trusted`);
`RD409 stale_version`; `RD400 placeholders_changed` when the `{name}` set differs from the text in force or a brace
is left outside a bare placeholder (a backstop under `validate`, which holds every other content rule). Writes the
next version, audited `core.sms_wording_set` with `key`, `guarded`, `version`, `was`, `old` and `new`. A change to a
`guarded` key also raises `core.security_alert('sms_wording_changed', 'high', key, ...)` with `actor`, `key`,
`version`, `old`, `new` and `notify`: the ids of every other active staff member holding `platform_settings` and every
active super, for the consumer that tells them.

## Owner-only maintenance (`rada_owner`, no process role)

### `core.assert_rada_owned() returns void`
Run by `post_migrate.sql` before anything else, so on every migrate. Raises (P0001, a message naming
`docs/runbooks/restore.md`) when any schema, function or relation in the Rada schemas is owned by a role other than
`rada_owner`. That is what `pg_restore --no-owner` produces: the restoring admin bypasses RLS, so every
security-definer procedure would run without it. Such a copy fails to migrate, so it cannot go live.

### `core.assert_no_public_execute() returns void`
Run by the restore drill (`RESTORE_CHECKS`) and `docs/runbooks/restore.md` section D on a restored copy, never by
`post_migrate.sql` (a function a migration adds is PUBLIC-executable until `grants.sql` re-runs). Raises (P0001, a
message with the count, the first function's signature and `docs/runbooks/restore.md`) when PUBLIC can execute any
function in the Rada schemas. That is what a restore without privileges produces: PostgreSQL's default EXECUTE for
PUBLIC comes back on every function, so any login could call internal procedures past `grants.sql`.

### `core.events_retire(p_consumer text) returns void`
Forgets a consumer that will never claim again, so it stops holding back the prune; its parked events go with it.
Irreversible on purpose, run from `docs/runbooks/db-outbox.md`; registering the name again starts a new cursor.
No process role holds it, so a typo or a peek cannot pin pruning and a worker cannot drop another consumer's
parks. An unknown name is `RD404 consumer_unknown`. Audited (`core.events_retire`, with the consumer, its last
acked event and how many parks went with it).

### `core.table_counts() returns table(schema_name text, relation text, rows bigint)`
Exact `count(*)` per base table in the application schemas, for the backup manifest and the restore
drill. A partitioned table appears once, as the parent, with the sum of its partitions. Includes
`core.schema_migrations` and `core.proc_versions`. Callable only as `rada_owner` (the backup job and the
drill connect as the owner); process roles get `42501`.

## Internal functions (no process role may execute these)

For reviewers: `audit.record`, `core.events_append`, `identity.permission_matrix` (table), `identity.assert_staff(p_actor, p_perm) returns text`,
`tenancy.assert_member(p_actor, p_tenant, p_perm) returns tenancy.membership_t`,
`tenancy.transfer_complete(p_actor, p_transfer)` (no permission check of its own: both callers assert and hold
the transfer row first), `tenancy.tenant_row`, `tenancy.transfer_row`, `identity.staff_has`, `identity.actor_kind`,
`identity.revoke_sessions_of`, `identity.login_event`, `identity.push_destination(p_user) returns table(token,
device_id)` (the one rule for where a push goes, at queue and at claim: the newest live token of an active device
that still holds an unrevoked, unexpired mobile session), `devices.luhn_ok(p_imei) returns boolean`,
`devices.enqueue_identify(p_imei, p_by) returns bigint` (the fixed `getinfo` the installer needs),
`fleet.plate_norm`, `fleet.plate_ok`, `fleet.vehicle_row`, `fleet.zone_set_row`, `fleet.stale_after`,
`fleet.learned_place_row`, `fleet.learned_place_name(p_name) returns text` (the one name rule),
`fleet.visible_learned_place(p_actor, p_tenant, p_place, p_perm) returns fleet.learned_places` (unscoped members only, row locked), `telemetry.retention_cut(p_months) returns date`,
`fleet.zone_at` (nearest centre, then the smaller radius, then the name in code-point order, the engine's rule),
`fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, p_perm, p_lock)`,
`trips.visible_trip(p_actor, p_tenant, p_trip) returns tenancy.membership_t` (the one trip access check of
`trip_get` and `trip_checkpoints_get`),
`fleet.link_device(p_tenant, p_vehicle, p_imei, p_by, p_effective_from)` (the link rules both the tenant path
and `install.job_activate` go through), `install.request_row`, `install.job_row`, `install.technician_row`,
`install.visible_job(p_actor, p_job, p_write, p_lock)`, `install.assert_checks_running(p_j install.jobs)` (the
gate of `job_check_begin` and the two reads after `visible_job`: `job_state`, `job_no_device`, `device_installed`;
plain plpgsql, not security definer; also of `job_identify` and `job_identify_get`),
`install.job_reach(p_imei) returns timestamptz` (the earliest time the two reads show: the later of 15 minutes
ago and the end of the unit's last vehicle link), `install.check_evidence(p_job, p_kind) returns text`
(`proven` or the reason a safety check is not: `not_begun`, `no_report`, `no_fix`, `no_on_off`, `quarantined`,
`not_attested`, `sim_mismatch`, else `unproven`; the one rule `job_record_check` and `job_activate` hold a pass
to; plain SQL, not security definer, reading `install.jobs`, `install.job_check_starts`, `telemetry.positions`
and `devices.devices` under the caller's `visible_job` context; a report counts by `received_at` since the start,
within 15 minutes, recorded no earlier than 120 s before it, never quarantined), `core.events_rebase(p_limit)` (also run by `db/post_migrate.sql`),
`core.events_from_another_cluster`, `alerts.next_opday_start`, `alerts.sms_day_open`, `alerts.sms_reserve(p_key, p_estimate_cents, p_class)` (the one reserve body), `alerts.alert_row`,
`alerts.notification_row`, `alerts.in_quiet_hours(p_at)` (the one reader of the window), `alerts.tenant_sms_cap`,
`alerts.phone_shaped`, `alerts.check_notice` (the validation every queueing path shares),
`alerts.visible_alert(p_actor, p_tenant, p_alert, p_perm, p_lock)`, `trips.hour_band`, `trips.iso_utc`, `trips.trip_row`,
`trips.is_paid_run(p_reason) returns boolean` (the one rule for a paid run), `alerts.recipient_entitled(p_role,
p_scope, p_permission, p_plate, p_money)` (the one rule for who hears a notice, at queue and at claim; a money
alert's notice also needs `payments_view`), `payments.inbox_stuck_after()` (15
minutes, the one meaning of a stuck inbox row), `payments.stage_window_max()` (2 hours, the ceiling of the
matcher's stage window and the reach of a hand assignment before a trip), `trips.close_stale(p_trip, p_ended,
p_end)` (the one stale close, used by `job_close_stale_trips` and `engine_apply`).
Since 0035 (section "Reports"): `payments.sees_money(p_m) returns boolean` (the one money property gate:
`payments_view` and the `payments` feature, failing closed), `payments.vehicle_day_takings(p_tenant, p_from,
p_to)` (the one money rule, hesabu and the reports), `tenancy.member_holds(p_m, p_perm) returns boolean` (a second
permission of an asserted membership, from the same matrix rows), `reports.cents_per_km(p_taken, p_km_m)`,
`reports.day_range(p_to, p_days)` (the one range check), `reports.scope_vehicles(p_m, p_from, p_to)`,
`reports.vehicle_day_figures(p_tenant, p_vehicles, p_from, p_to)`, `trips.odometer_advance(p_vehicle, p_tenant,
p_after, p_to)` (`engine_apply` only), `trips.odometer_tally(p_imei, p_after, p_to, p_seed_at, p_seed_m)` (the one
count of odometer km, live and refilled), and the trigger function `trips.vehicle_days_apply()`. None is security
definer; each reads under its caller's context.
`billing.feature_enabled(p_tenant, p_feature) returns boolean` (the one rule for what a tenant's package gives it
now; since 0034 the real body, never null, `RD400 feature_unknown` for a key not in `billing.features`; section
"Billing") and `billing.require_feature(p_tenant,
p_feature)` (RD403 `feature_off`; member procedures call it after `assert_member`). Both are plain, not security
definer, so they read under the calling procedure's context, and neither is ever called on a recording path.
`assert_member` sets `app.tenant_id` to the tenant and `app.bypass_rls` to `off` for the rest of the
transaction (`set_config(..., true)`); `assert_staff` and the machine paths set `app.bypass_rls = on`.
Every procedure sets its own context at entry and never relies on what a previous call in the same
transaction left behind (`db/REVIEW.md`, enforced by `db/tests/core/conventions.sql`).

## Changelog

- 2026-10-16: week-1 contract published. Ready for the app session: all `rada_listener` procedures,
  the `rada_api` devices procedures and `telemetry.latest_for_tenant`, the `rada_worker` telemetry
  and outbox procedures. Breaking pre-release change: `audit.list_for_tenant(uuid, integer)` replaced
  by the three-argument form with the actor. Planned next (week 2): `identity.*` sessions and OTP,
  `tenancy.*` tenants, invites, support grants; `fleet.*`; `install.*`.
- 2026-10-16 19:30: identity, tenancy and abuse-control contract published (section "Role `rada_api`:
  identity, tenancy and abuse controls"; worker jobs and `core.security_alert` under `rada_worker`).
  Changes against the security request: `identity.permission_matrix` replaces the week-1 seed tables
  and carries `customers_edit` (super, ops); `tenancy.assert_member` accepts a staff actor under an
  active support grant; `pin_device_register` returns `active` or `pending` instead of raising;
  `session_get_actor` is `setof` with zero rows when none; the OTP wrong-attempt counter is not reset
  by a resend. Added beyond the request: users, phone change, invites, member management, tenant
  management, ownership transfers, device listing, `login_events_since`. Also new for the app:
  `telemetry.latest_for_device`, `telemetry.positions_for_device`.
- 2026-10-16 23:55: staff permission names follow the security track's rename (`requests-to-db.md`, addendum
  18:20): the staff inventory permissions are `inventory_view` and `inventory_edit`, the tenant permission
  `devices_view` keeps its name, so one name no longer means two things. Applied to the seeded matrix and to
  every `identity.assert_staff` call of the devices procedures and `telemetry.visible_device`.
- 2026-10-17: fleet contract published: vehicles, effective-dated payment targets and device links, versioned
  zone sets, the live-map procedure, and three worker reads (`vehicle_for_imei`,
  `vehicle_by_payment_target`, `zone_set_for_engine`). Two decisions worth reading before coding against it: a
  payment target and a device link are effective-dated rows rather than columns, so money and trips always
  resolve against what was in force at their own timestamp; and there is no foreign key from
  `fleet.vehicle_devices` to `devices.devices`, because a constraint referencing a forced-RLS table does not
  survive a restore (ADR-0025), so the device is verified inside the procedure. `fleet.learned_places` is
  deferred to the trips module, where the engine decides its shape. Migration number 0011 stays reserved for
  restoring the two foreign keys if the managed cluster's restore role turns out to hold `BYPASSRLS`, so fleet
  is migration 0012.
- 2026-10-17: install contract published (migration 0015): requests, technicians, jobs with the state machine
  `scheduled` to `checks_running` to `live` or `returned`, field checks and photo metadata, and
  `install.job_activate` as one transaction that links the device, commissions it, closes the request and
  appends the billing and owner-notification events, or changes nothing. Every step is idempotent, because the
  technician's phone is on one bar of signal and will retry. A technician is never a member of the tenant, so no
  procedure here takes a tenant from the caller: it comes from the job.
- 2026-10-17: trips contract published (migration 0016). The engine stays in the worker and the database owns
  the durable state per vehicle, the trips, and the guarantee that a batch lands whole: `trips.engine_apply` is
  one transaction taking the state, the cursor and the trips the batch touched, upserting each trip on
  `(vehicle_id, started_at)` so a recomputed batch updates rather than duplicates. `expected_cents` and
  `taken_cents` are on `trips.trip_t` from the start but stay null until the payments module fills them, so the
  app's trip screen needs no second shape later.
- 2026-10-17: payments contract published (migration 0017). Three rules decide the shape: the inbox takes the
  raw body before any parsing and never refuses on content, so nothing is lost at the door; deduplication is on
  `payments.payments.trans_id` in `job_process_inbox`, never in the inbox, because two confirmations of one
  TransID are both evidence and only one is a payment; and a payment resolves against the payment target in
  force at its own `trans_time`, not the one in force now. A manually attached payment is `assigned` rather than
  `matched`, so a report can always separate measured money from stated money.
- 2026-10-23: trips, on the app's request: a closed trip carries `reason` in `p_trips` (stored as
  `close_reason`, appended to `trips.trip_t`, migration 0018); `engine_apply` adds `trip_id` to every
  `trips.trip_closed` it appends; `job_close_stale_trips` emits the engine's payload shape with `reason: stale` and
  renames a `-live` route key to `-stale`; expected takings exclude `long_stop`, `gap` and `stale` closes.
- 2026-10-23: alerts contract published (section "Alerts"): alerts with a per-tenant dedupe key, the notifications
  outbox with per-tenant daily caps, the durable SMS budget agreed with adapters, and the first rule job
  (`job_trip_payment_alerts`). Not implemented yet; reviews requested from adapters and app.
- 2026-10-23: payments, on the app's review (High): a payment whose vehicle is known is stored `pending` and its
  trip is decided only once the vehicle's engine cursor is `p_settle` past it (migration 0019);
  `job_process_inbox` gains `p_settle` and returns `pending, duplicates, rejected, matched, unmatched`; a payment
  pending a day becomes `unmatched`; `mark_reversed` accepts a pending payment; `hesabu` counts pending money and
  counts paid runs. trips: `trips.is_paid_run` (internal) is the one rule for a paid run (`arrived`,
  `short_turn`), used by expected takings, `hesabu` and the payment alerts.
- 2026-10-23: alerts contract revised on the adapters and app reviews before any SQL. `parked` wakes at
  `not_before` without counting an attempt; the tenant cap is taken at claim, once per row, and parks until the next
  operating day; `notification_begin_send` is the fence that lets an expired claim be requeued when nothing was
  sent (instead of reading the SMS ledger); the claim resolves `destination` and parks `no_contact` itself;
  `expires_at` on every notification (alerts 12 h, notices 72 h) and status `expired`; quiet hours 21:00 to 06:30
  for non-critical rows; `alerts.notify_members` is the one fan-out; dedupe is per tenant;
  `job_release_stale_claims` became `job_notifications_sweep`; `sms_budget_reserve` takes `p_class` (`otp`,
  `notice`) with a notice share (seeded 70 %, refusal `notice_share`) and `sms_budget_status` returns
  `notice_share_pct`; `sms_budget_set` takes the share and wakes budget-parked rows; `quiet_hours_set` is new;
  `job_trip_payment_alerts` keys on `trips.is_paid_run`, waits for the inbox and the matcher, skips vehicles with
  no payment target (raising `payment_target_missing`), notifies once per kind per vehicle per day, and takes
  `p_low_ratio`; the lists page by keyset.
- 2026-10-23: outbox delivery is commit-safe (migration 0021, ADR-0032, app's High finding). `core.events` records
  the writing transaction; `events_claim` delivers only events below the oldest open writer, in `(xid, id)` order;
  the cursor is that pair; `events_ack` ignores an id a claim could not have delivered. Signatures unchanged. Across
  transactions, events now arrive in the order the transactions began writing, not in `id` order.
- 2026-10-23: on app's review of 0021, `core.events_rebase` heals the outbox after a dump is restored into a new
  cluster (run by `post_migrate.sql`, `events_claim` and `job_prune_events`); the horizon is documented as
  cluster-wide and the database sets `idle_in_transaction_session_timeout = 5min`. `fleet.zone_at` breaks a
  distance tie on the smaller radius, then the name, and its longitude box scales with latitude. Built and granted:
  `alerts.sms_budget_reserve`, `sms_budget_settle`, `sms_budget_status`, `job_release_stale_sms_reservations`,
  `sms_budget_set`; `sms_budget_reserve` returns a null `retry_after` when allowed.
- 2026-10-23: alerts implemented to this section (`db/procs/alerts/015` to `370`, migration 0022 for the trips
  index the rule job reads, ADR-0033). Precisions found while building: `kind` is at most 34 characters so
  `alert.<kind>` is a template; title, body and params refuse anything shaped like a phone number
  (`alerts.phone_shaped`); `notify_members` raises `alert_not_found` for another tenant's alert; a lease that runs
  out before `begin_send` is no longer held; the sweep is capped at 5000 rows per case per call;
  `job_trip_payment_alerts` counts trips, raises `payment_target_missing` once per vehicle and skips tenants that
  are not active; `tenant_cap_set` raises `cap_invalid` and `tenant_not_found`.
- 2026-10-23: trips, on app's review (A1 High, A5, A8; DB-14): `engine_apply` keeps its signature and changes
  behaviour. A stored live trip the batch does not name is closed as stale before the batch is written, so an
  engine that starts from scratch recovers instead of being refused `live_trip_conflict` for ever (that code now
  means only a batch with two live trips). A batch at exactly the stored cursor is a repeat and returns `0, 0`; a
  lower sequence at the same cursor time is `cursor_backwards`. `trips.trip_closed` is appended once per close. An
  engine-closed trip is never reopened; a stale-closed trip may be resumed and closed by the engine, which clears
  `stale_close` and announces its close as a correction for the same `trip_id`. `job_close_stale_trips` skips a
  trip the engine is writing; both share the internal `trips.close_stale`.
- 2026-10-23: on the db review round (three High, one Medium, one Low), signatures unchanged except the internal
  rebase. DB-01: `hesabu` counts unmatched money whose vehicle is known, so a dead tracker no longer takes fares off
  the number. DB-07: matched and assigned money counts on its trip's operating day. DB-16: `job_invariants` adds
  `inbox_stuck` and `pending_overdue` and drops the tautology `states_sum`. DB-03: a stuck inbox row
  no longer holds back every tenant's payment alerts while newer rows have verdicts. DB-02: `core.events_rebase`
  takes no table lock, moves restored cursors once and rewrites in batches (10000 per claim or prune, all in the
  migrate); claims deliver nothing until it is done.
- 2026-10-23: install, on app's review (A3, latent High): `technician_upsert` is a full replace with every argument
  required (`p_active` is now in the published signature; it always existed). Empty `p_fleets_allowed` and null
  `p_active` are refused (`fleets_invalid`, `active_invalid`); the audit row carries old and new values.
- 2026-10-23: trips, app's Low: `engine_state_get.live_trip` times are in the fixed-width UTC form of the payloads.
- 2026-10-23: payments and fleet, on both reviews. DB-17/A11: `unmatched_list` and `assign_unmatched` apply the
  member's vehicle scope (outside it is `payment_not_found` or `trip_not_found`). DB-05: one matcher pass at a time
  places payments (a tried transaction advisory lock), and `notification_claim_batch` locks the day counters in
  tenant order, so concurrent workers no longer deadlock. DB-10: `job_process_inbox` takes `p_stage` (1 minute to
  2 hours, `stage_invalid`; settle at least the stage), and a hand assignment reaches 2 hours before a trip. A10:
  `cash_handin_set` states the note and the version it read (`cash_handin_version` when stale), new
  `cash_handin_get`, `cash_handin_t.version` (migration 0023); `fleet.vehicle_update` clears a field named in
  `p_clear` (`clear_invalid`). App's A15: route keys use `--` between the ends.
- 2026-10-23: alerts, on the db review. DB-04: every claim issues a `claim_token`, returned with the row, and
  `notification_begin_send` and `notification_mark` take it in place of the worker name, so a sender whose claim
  was taken back cannot pass the fence once the row is claimed again under the same name. DB-06: a notice queued by
  `notify_members` keeps its permission and vehicle, and the claim fails it `recipient_out_of_scope` when the
  member has since lost either (migration 0024).
- 2026-10-23: alerts, on the db review and adapters' F11. DB-08: the `payment_target_missing` key names the lapse
  (`payment_target_missing:<vehicle>:<lapsed target or never>`), so a till that lapses again after a fix is
  alerted; `raise_alert` keeps one incident per key. F11: `sms_budget_set` takes a notice share of 10..90 (migration
  0025 tightens the stored checks). Signatures unchanged.
- 2026-10-23: SMS budget, on the db review (DB-19, DB-15 part 1, agreed with adapters). New
  `alerts.sms_budget_reserve_notice(p_key, p_estimate_cents)` for both roles, and `rada_worker` no longer holds
  `sms_budget_reserve`, so the worker cannot reserve as `otp`. `sms_days` counts OTP's own use (migration 0026),
  and the notice share compares notice use (the total minus OTP), in cents and in messages, instead of the day's
  total. Refusal order unchanged. `sms_budget_status` appends `otp_spent_cents`, `otp_messages`,
  `otp_reserved_cents` and `otp_reserved_count` (DB-15 part 3, landed with app's `BudgetStatus`).
- 2026-10-23: outbox step 1, on app's A6 and the db review (DB-09, DB-12, DB-13), agreed with app; migration 0027,
  ADR-0032 third amendment. New for `rada_worker`: `core.events_register` (start required), `events_park`,
  `events_parked_list`, `events_unpark`, `events_claim_unparked`, `events_parked_done`; owner-only
  `events_retire`. `events_claim` skips a cursor another transaction holds and remembers what it delivered;
  `events_ack` never passes that; the prune keeps parked events; consumer names follow one grammar. Signatures of
  the existing procedures unchanged. Step 3 (claims refuse unregistered consumers, `events_backlog` appends
  `parked`) lands with app.
- 2026-10-23: payments, for the DB-03 sweeper (app's request). New `payments.inbox_stuck_list(p_limit)` for
  `rada_worker`, and the three inbox marks for `rada_worker` as well, so a stuck body is judged through the
  webhook's own step. Granted in steps, after app's worker wrapper named them.
- 2026-10-23: three decisions relayed by security (S2, S3, S4), migration 0028. S2: `payments.unmatched_list`
  (tenant path) and `assign_unmatched` refuse a member with a vehicle scope with `RD403 permission_denied`, instead
  of filtering to the scope. S3: new staff permission `platform_settings` (super, ops; 89 cells), which gates
  `alerts.sms_budget_set` and `quiet_hours_set` instead of `customer_billing_edit`. S4 step 1: an OTP share of the
  day's SMS, refusal `otp_share`; `sms_budget_set` takes `p_otp_share_pct` (50..90, null keeps it), seeded at 100
  (off). Step 2 seeds 80, makes the parameter required and appends `otp_share_pct` to `sms_budget_status`.
- 2026-10-23: outbox step 3, with worker. `core.events_claim` no longer registers a consumer, and `events_claim`,
  `events_ack` and `events_parked_done` raise `RD404 consumer_unknown` for an unregistered one; `events_backlog`
  appends `parked`. Landed in one batch with worker's `Backlog.parked`.
- 2026-10-23: security's review of 0028. `tenancy.invite_create` and `member_set_role` refuse an empty or all-blank
  vehicle scope with `RD400 vehicle_scope_empty`; before, it was stored as null, which means every vehicle.
- 2026-10-23: `core.job_prune_events` takes `p_limit` (default 10000, 1..100000) and deletes at most that many
  events per call (DB-11, worker's and app's ask); the caller repeats while a call returns the limit.
- 2026-10-23: security's Low on the outbox review. `core.events_unpark` (when it releases a park) and
  `core.events_retire` write an audit row; signatures unchanged.
- 2026-10-23: install batch, written by app on db's behalf (A2, A9; migration 0030). New
  `install.job_check_begin`, `install.job_device_status`, `install.job_positions` for `rada_api`, and the internal
  `install.check_evidence`. `job_record_check` refuses an unproven pass (`check_not_begun`, `check_unproven`),
  `job_activate` re-checks (`checks_unproven`), and `job_scan` drops the windows with the checks on a rescan.
  Signatures of existing procedures unchanged. The install status vocabularies are now listed.
- 2026-10-23: S4 step 2, migration 0029: the OTP share goes live at 80 % (held to 50..90), `sms_budget_set`'s
  `p_otp_share_pct` is required, and `sms_budget_status` appends `otp_share_pct`. Landed with app's `BudgetStatus`
  and ops' test values, after adapters' contract cases passed the share.
- 2026-10-23: geocoder place cache, migration 0031: `fleet.place_cache` and `place_cache_get`, `place_cache_put`
  (both roles), `job_prune_place_cache` (worker), to adapters' reviewed shapes; F3's staff `place_cache_purge`
  (`platform_settings`, dry run, delete or block, audited). Landed after app left the four out of its fleet
  wrapper sets.
- 2026-10-23: install batch, review fixes by app (db's L1 to L3, security's I1 and I2; signatures unchanged).
  `fleet.link_device` (so `vehicle_link_device`) refuses a unit scanned on a job still running checks with
  `RD409 device_on_other_job`, and `job_activate` marks its job live before it links; `job_check_begin`,
  `job_device_status` and `job_positions` refuse a unit fitted to a vehicle with `RD409 device_installed`
  (internal `install.assert_checks_running`); `job_device_status` holds its latest report to 15 minutes and
  leaves out a quarantined one; `job_record_check` refuses a null kind or result with its `RD400` hint instead
  of a not-null violation.
- 2026-10-23: install, app's stock-unit finding (signatures, grants and hints unchanged). `job_activate`
  allocates a unit still in Rada's stock to the job's tenant before it links (`online` or `assigned` by its
  connection, its latest report with it, audit `devices.device_allocated`); before, such a visit ended in
  `device_not_found`. `job_return` leaves the unit untouched, so a stock unit stays in stock.
- 2026-10-23: install review Lows, written by app on db's behalf (db's P1 and R1, security's J1 and J2). New
  `install.job_identify_get` for `rada_api`, the technician's read of their identify reply; `job_identify` takes
  the read gate (`device_installed`), and `devices.enqueue_identify` reuses a queued identify only for the same
  user. `job_device_status` and `job_positions` start their reach at the unit's last unlink when that is later
  (internal `install.job_reach`). `job_photo_record` refuses a null kind or content type with `photo_invalid`.
  Other signatures unchanged.
- 2026-10-23: ops review, H1: `core.assert_rada_owned()` (owner-only) runs first in `post_migrate.sql` and refuses
  a database whose Rada objects are not all owned by `rada_owner`, which is what a `pg_restore --no-owner` leaves.
- 2026-10-23: adapters' L1 on 0031: `place_cache_purge` by cell with a block inserts the blocked row when the cell
  is not cached (its dry run counts 1), and refuses a cell outside the cache's ranges with `purge_invalid`.
- 2026-10-26: ops' ask after H1: `core.assert_no_public_execute()` (owner-only) for the restore drill and
  `restore.md` D, refusing a copy where PUBLIC can execute any Rada function.
- 2026-10-26: DB-20 step 1, SMS delivery reports (migration 0032). `notification_mark` takes `p_provider` and
  `p_provider_ref` (defaults null, so five-argument calls are unchanged) and keeps them on a `sent` row, unique per
  provider (`RD400 provider_ref_invalid`; a ref already held: `sent`, no ref, `provider_ref_taken`). New table
  `alerts.delivery_reports` and `delivery_report_record` (`RD400 report_invalid`), not granted until step 2. The
  settings are the user's numbers now, no longer placeholders.
- 2026-10-26: DB-20 step 2, after app's pending set: `delivery_report_record` is granted to `rada_api`;
  `alerts.notification_t` gains `delivery`, `delivery_reason` and `delivery_at` at the end (`notifications_list`);
  `alerts.job_prune` returns a third column, `reports`.
- 2026-10-26: `trips.engine_work_list` for `rada_worker`, written by app on db's behalf: the trip runner's list
  of vehicles with positions past their engine's cursor, one device link each. No migration.
- 2026-10-26: `trips.engine_attempt_failed` for `rada_worker`, written by app on db's behalf (worker's REL-01): a
  vehicle whose batch failed goes to the back of the work list, so failing vehicles cannot starve the rest. No
  migration.
- 2026-10-26: one status per hint, written by app on db's behalf. `telemetry.ingest_batch` raises
  `device_retired` as RD409 (was RD403), as every other procedure does; `devices.get_profile`'s lookup miss is
  the new `RD404 profile_not_found` (was `model_unknown`; `add_to_stock` keeps that one, as RD400);
  `fleet.zone_set_publish` raises `zone_set_too_large` as RD409 (was RD400), as `zone_upsert` does. No migration.
- 2026-10-26: the daily jobs are bounded per call, written by app on db's behalf. `alerts.job_prune` takes
  `p_limit` (each of its three deletes); `trips.job_refresh_expected_takings` takes `p_limit` and returns
  `(cells, stamped)` instead of the cell count; `telemetry.job_apply_retention` no longer deletes device events,
  and the new `telemetry.job_prune_device_events(p_keep_months, p_limit)` (`rada_worker`) does, bounded. The worker
  repeats each while it returns its limit. No migration.
- 2026-10-26: `devices.job_prune_rejected` takes `p_limit` too (at most that many rows per call, oldest first), so
  a scanner that grew the table cannot make its prune a long write. The one-argument signature is dropped.
- 2026-10-26: learned places, migration 0033, from app's drafts: `fleet.learned_places` and
  `fleet.learned_place_visits` (forced RLS), type `fleet.learned_place_t`; `learned_place_observe` and
  `job_prune_learned_visits` for `rada_worker`; `learned_places_list`, `learned_place_rename`,
  `learned_place_dismiss` and `learned_place_promote` (through `fleet.zone_upsert`) for `rada_api`. Observe
  counts only a trip closed with the kind's reason. Section "Learned places". New hints `cell_invalid`,
  `point_invalid`, `place_not_found`, `place_promoted`.
- 2026-10-26: `alerts.notification_release(p_id, p_claim)` for `rada_worker` (worker's ask): the claim holding a
  row it has not begun to send hands it back, `queued` in its place, no attempt, the tenant-cap slot kept;
  `RD409 notification_state` after `begin_send`. No migration.
- 2026-10-26: `billing.feature_enabled(p_tenant, p_feature)` and `billing.require_feature(p_tenant, p_feature)`,
  internal, no grant, with their final signatures, so the report procedures and the gates can call them before
  billing lands. Every feature is on until migration 0034. New hint `feature_off`. No migration.
- 2026-10-27: the package gates (billing spec section 8; signatures and grants unchanged, no migration).
  `RD403 feature_off`, after the membership: `alerts` on `alerts.list_for_tenant`, `alert_get`, `acknowledge`,
  `resolve`; `learned_places` on `fleet.learned_places_list`, `learned_place_rename`, `learned_place_dismiss`,
  `learned_place_promote`; `remote_commands` on `devices.enqueue_command`, tenant path only; `payments` on
  `payments.assign_unmatched`, `cash_handin_get`, `cash_handin_set` (after the vehicle lookup).
  `alerts.job_trip_payment_alerts` skips a tenant without both `alerts` and `payments`. The payments reads
  (`list_for_day`, `hesabu`, `unmatched_list`) are gated with the reports (0035), and the trip money columns are a
  property gate after it.
- 2026-10-27: billing, migration 0034 (section "Billing", from `specs/billing.md` draft 6 and ADR-0035): the
  billing tables and `core.collection_shortcodes`, 16 types, 41 `rada_api` and 4 `rada_worker` procedures and 54
  internal ones; staff movements under the approval engine; `billing.feature_enabled`'s real body
  (`RD400 feature_unknown`). Elsewhere: `payments.job_process_inbox` returns `collected` and `mismatched` at the
  end, `inbox_append` takes `daraja_billing`, `mark_reversed` accepts a `collection` payment,
  `fleet.vehicle_set_payment_target` raises `RD409 shortcode_reserved`. New hints in `errors.md`.
- 2026-10-27 night: migration 0038 (SEC-42). `identity.users.trusted_from` and the internal `identity.staff_trusted`. New hint `RD403 staff_untrusted` from `billing.movement_open`, `billing.approval_decide`,
  `core.collection_shortcode_set_advertised` and `_retire` (on an ask), `_retire_approve` and `_advertise_approve`. The security alert `staff_trust_reset` from
  `identity.staff_password_set` and `staff_totp_set` (set by someone else), `staff_role_set`, `user_create` (staff) and `user_set_status` (reactivation).
  No signature or grant changes.
- 2026-10-27 late night: the 32 old-form `tenant_rows` policies read each setting through a scalar subquery (once
  per statement), as billing's already did; same meaning, `tests/core/conventions.sql` pins the form. No signature
  or grant changes.
- 2026-10-27: reports, migration 0035 (section "Reports", from `specs/reports.md`; drafted by worker, reviewed by
  db and security): `reports.fleet_days`, `vehicle_days` and `export_rows` for `rada_api`, three types,
  `trips.odometer_days` (IO 16 km per vehicle-day, keyed with the tenant) and `trips.vehicle_days` (the closed
  trips per vehicle-day, kept by a trigger on `trips.trips`, keyed with the tenant, backfilled). `hesabu` reads
  the takings through `payments.vehicle_day_takings`; `list_for_day`, `hesabu` and the tenant path of
  `unmatched_list` are gated on `payments`. `payments.job_invariants` gains `vehicle_day_totals`. The stamp and
  the stale-trip job take the placing pass's lock. New indexes: `trips_by_tenant_start`, `payments_loose_by_day`,
  `cash_handins_by_tenant_day`.
- 2026-10-27: Pull, migration 0036 (section "Pull", from `specs/billing.md` sections 5.2 and 5.7;
  drafted by adapters, 090's three new rows by worker, reviewed by db and security): `billing.receipt_verify` and
  `statement_lines_for_day` for `rada_api`; `billing.pull_window`, `statement_record`, `job_verify_receipts` and
  `statement_pulled` for `rada_worker`; internal `account_named`, `receipt_verify_apply`, `receipt_verify_check`,
  `statement_pays` and `account_text`. Tables `billing.statement_lines` and `statement_pulls`.
  `billing.receipts.unverified_why`, and `verified_by` gains `staff`. `billing.approval_actions.min_needed`, and
  the eighth action `receipt_verify` (floor 1). `billing.account_errors.job` gains `verify` (kind `account_verify`
  in `set_aside_list` and `set_aside_clear`). `job_invariants` returns 36 rows: `statement_pull_late_30m`,
  `receipt_off_over_ceiling_7d` and `_1h` are new, and `statement_unmatched_1h` and `statement_conflict` now count.
  `payments.payments` gains `payments_collection_has_shortcode`. New hint `RD400 lines_invalid`. New indexes:
  `statement_lines_by_time`, `statement_lines_unmatched`, `statement_lines_conflict`, `receipts_off_over_ceiling`,
  `audit_log_verify_set`. No existing signature changes.
- 2026-10-28: bounded identity prunes (security's M1 and L1; no migration). `identity.job_prune_rate_limits` takes
  `(p_keep, p_limit)`, keeps 1 to 30 days, also prunes `identity.budget_hits` and returns `(hits, budgets)`;
  `identity.job_prune_login_events` takes `(p_keep, p_limit)` and keeps 30 to 730 days. Both raise `RD400
  window_invalid` and `limit_invalid`, and the one-argument versions are dropped (neither was scheduled).
  `devices.job_prune_rejected` holds its cut-off to at most a day ago; its signature is unchanged.
- 2026-10-28: `identity.users_list` matches `q` literally (`%`, `_` and the backslash are escaped before LIKE;
  security's info). Signature, grants and filter keys unchanged.
- 2026-10-28: `billing.period_at` is plpgsql, so its plan is kept for the session (about 0.5 ms a call down to
  0.07, and `feature_enabled` with it; app's cost item). Signature, result and grants unchanged.
- 2026-10-29: `trips.list_for_day`, `trip_get` and `live_for_tenant` null `expected_cents` and `taken_cents` unless
  `payments.sees_money` (written by the release session on db's behalf, reviewed by db 2026-10-30). Signatures and
  grants unchanged.
- 2026-10-30: `trips.expected_for_route` raises `RD403 feature_off` on a package without payments, as the payments
  reads do. Signature and grants unchanged.
- 2026-10-30: SMS wordings (section "SMS wordings", migration 0041): `core.sms_wording_get` (rada_api,
  rada_worker), `sms_wordings_list`, `sms_wording_history` and `sms_wording_set` (rada_api, staff
  `platform_settings`); nine keys `guarded` (identity and billing, security's W4).
- 2026-10-30: `alerts.notification_claim_batch` fails a row whose alert was resolved (`alert_resolved`) or
  acknowledged and not critical (`alert_acknowledged`) before the SMS went out (worker's ask). Signature unchanged.
- 2026-10-30: `trips.list_for_day` pages with `p_before` and `p_limit` (the four-argument form is dropped; its
  calls still resolve through the defaults), and the three trip reads call `trips.trip_row` once per row.
- 2026-10-30: `audit.list_all` (rada_api, staff `audit_view_all`), drafted by security.
- 2026-10-30: security's P1, P2 and A1, bodies only, no signature or grant change. The `payments.assigned` audit
  row carries `vehicle_was`; `payments.hesabu` keeps a vehicle that is no longer active on a day it has a figure;
  the alert reads hide `no_payment` and `low_payment` without `payments.sees_money` (internal
  `alerts.is_money_kind`).
- 2026-10-30: migration 0042 seeds the guarded `security.alert` wording (the user's go-live, text approved as
  written), in one window with adapters' catalogue key. No procedure, grant or signature change.
- 2026-10-30: zones may have several termini (the user's decision on adapters-3's Z6 finding). Migration 0043 drops
  `fleet.zones_one_main`; `fleet.zone_upsert` sets only this zone's `main` (an update takes what was sent);
  `fleet.zone_set_publish` refuses only a set with no main zone. No signature or grant change.
- 2026-10-30: new `devices.assign_to_fleet` (rada_api, staff `inventory_edit`): a stock tracker into an active
  fleet, so the owner's tracker link works before install jobs ship (Sprint Z gap, approved by the coordinator).
- 2026-10-30: migration 0044 seeds the guarded `identity.step_up_code` wording (security's ask; the sign-in text
  word for word), after adapters' catalogue key. No procedure, grant or signature change.
- 2026-10-31: the legacy history import (section "legacy history import", migration 0045): `positions.source`, the
  staff permission `legacy_import` (super), `trips.history_spans` and seven rada_api procedures:
  `telemetry.legacy_seam`, `legacy_import_batch`, `legacy_day_counts`, `fleet.legacy_backdate_link`,
  `trips.history_plan`, `history_positions` and `history_apply`. `trips.job_refresh_expected_takings` and
  `alerts.job_trip_payment_alerts` skip history trips (internal `trips.is_history`); their signatures are
  unchanged. Fourteen new hints.
- 2026-10-31: automatic zones (section "Automatic zones", migration 0046): the staff permission `stage_catalogue`
  (super, ops; 92 cells), the stage catalogue tables, the tenant's automatic layer, owner overrides and night spots,
  `zone_sets.origin` and `based_on`, `zones.auto_key`, and `alerts.settings.auto_zones_hold_days`. New rada_api
  procedures `fleet.stage_catalogue_load`, `stage_catalogues_list` and `alerts.auto_zones_hold_set`; new
  rada_worker procedures `fleet.auto_zone_sources`, `auto_zones_list`, `zone_set_auto_publish`,
  `stage_catalogues_list`, `stage_stops_list` and `stage_routes_list`. `fleet.zone_set_create`, `zone_set_publish`
  and `alerts.job_trip_payment_alerts` change behaviour (owner overrides, the fill, the SMS hold); their signatures
  and grants are unchanged. Six new hints; `zone_set_auto_publish` also raises `tenant_not_found`,
  `vehicle_not_found`, `zone_set_empty` and `main_zone_required`.
- 2026-11-02 (db-owner-1, security's L1 on Z4): `devices.clear_quarantine` gains `p_expected_iccid text default
  null` (signature `(uuid, text, boolean, text)`, the three-argument one dropped, grants moved). With
  `p_accept_iccid`, an expected ICCID distinct from the attested one under the row lock refuses RD409
  `attestation_changed`; audit meta gains `expected_iccid`. Three-argument calls keep working through the default.
- 2026-11-02 (db-owner-1, security's read-trail Low): `identity.user_get` writes `users.viewed` `{user}` for a read
  of another user, and `identity.users_list` writes `users.listed` `{kind, status, q, limit, offset, rows}` per answered
  call, both after the read. No signature, grant or return change.
- 2026-11-02 (db-owner-2, security's last-super Low): `identity.user_set_status` refuses RD409 `last_super` when
  disabling the last active super and `super_admin_cap` (RD409) when enabling a disabled super while two are active;
  `identity.staff_role_set` refuses RD409 `last_super` when demoting the last active super. Both check under the
  `super_admin_cap` advisory lock, which 225 now takes before its row lock. No signature, grant or return change.
- 2026-11-02 (db-owner-2, security's open point on A1): a money alert's SMS (`no_payment`, `low_payment`) is
  queued and claimed only for members whose role also holds `payments_view`. `alerts.recipient_entitled` (internal)
  gains `p_money`; `notify_members` takes it from `p_alert`'s kind, `notification_claim_batch` from the row's alert
  (a lost `payments_view` fails the row `recipient_out_of_scope`). No public signature, grant or return change.
- 2026-11-02 (db-owner-1, security's S-1 and the app's go on Z4): `devices.clear_quarantine` with `p_accept_iccid`
  and a null `p_expected_iccid` now refuses RD400 `expected_iccid_required` (the null skip is gone; three-argument
  accept calls are refused). Audit meta carries `expected_iccid` only with `p_accept_iccid`. No signature, grant or
  return change.
- 2026-11-02 (db-owner-1, security's S-2 Info): `identity.staff_role_set` takes the `super_admin_cap` advisory lock
  before `assert_staff`, so the actor's permission is read under it. Error order unchanged. No signature, grant or
  return change.
- 2026-11-02 (db-owner-2, the security reserve on notices): migration 0048 adds `security_reserve_pct` (default 5,
  1..20 and below `notice_share_pct`) to `alerts.settings` and `alerts.sms_days`, and class `security` to
  `sms_reservations`. New `alerts.sms_budget_reserve_security(text, integer)`, granted to `rada_worker` only; a notice
  now stops at the share less the reserve (refusal `notice_share` for both). `sms_budget_reserve` keeps refusing all
  but `otp` and `notice`. New `alerts.sms_budget_set_v2(..., p_security_reserve_pct)` for `rada_api`; the 6-arg
  `sms_budget_set` keeps the reserve. `sms_budget_status` appends `security_reserve_pct`, `security_reserve_cents`,
  `security_reserve_messages`. One body, internal `alerts.sms_reserve`. pgTAP `tests/alerts/security_reserve.sql`.
- 2026-11-02 (db-owner-1, security's S-4 Low on /jobs): `install.job_scan` answers a unit another tenant holds with
  RD404 `device_unknown`, the same message as one outside inventory, right after the lookup and before the retired,
  faulty and fitted checks. The hint device_wrong_fleet (RD403) is no longer raised anywhere and is gone from errors.md. No
  signature, grant or return change.
- 2026-11-02 (db-owner-1, security's Info on the money SMS gate): `alerts.notification_enqueue` refuses any
  `alert.<kind>` template with RD400 `template_invalid`, after `check_notice`, so a money alert's text cannot be
  queued as a row with no alert, which the claim could not gate. No caller does this today. No signature, grant or
  return change.
- 2026-11-02 (db-owner-2, security's Trackers Low): `devices.list_devices` takes an `after_imei` filter key, a
  keyset cursor in imei order. No signature, grant or return change; callers that leave it out see today's order.
- 2026-11-02 (db-owner-1, adapters(b)'s prune shape with worker(b)'s cases): `alerts.job_prune`,
  `core.job_prune_events`, `core.events_rebase` and `fleet.job_prune_learned_visits` choose their page first and
  delete or rewrite it through the primary key, so a call reads its page, not the table; the same rows, order and
  counts. `alerts.job_prune` keeps 7 to 730 days (it refused 721 to 730, since `interval '2 years'` compares as 720
  days). `devices.job_prune_rejected` checks its cut-off again on the row deleted, so a scanner retried while the
  prune waited is kept. Migration 0049: a BRIN on `telemetry.device_events(time)`, with `autosummarize`. No
  signature, grant or return change.
- 2026-11-02 (db-owner-2, security's I-1 on the prune shape): `alerts.job_prune` checks the page's condition again
  on the notification and the reservation it deletes, so a notification requeued or a settled key re-reserved
  while the prune waits on its row is kept.
  `alerts.sms_budget_reserve` sets its own RLS context at entry (the conventions test). No signature, grant or
  return change.
- 2026-11-02 (worker-3 on db's behalf, db-owner-3's design, reviewed and adopted by db-owner-3): new `alerts.job_tracker_silent(interval, integer)`
  for `rada_worker`, raising `tracker_silent` once per silence of a linked tracker. Its wording seed is migration
  0050. A new function and grant; no other signature changes.
- 2026-11-02 night (db-owner-3, ops-and-security-4's item on the user's word): new `identity.staff_phone_set(uuid,
  uuid, text)` for `rada_api`, so a staff user's phone is set through a procedure rather than a one-off update. Errors
  `phone_invalid` and `phone_in_use` gain it in `errors.md`. A new function and grant; no other signature changes.
- 2026-11-02 night (db-owner-4 built, db-owner-3 finished; trips-engineer-4's W1-app late records): migration 0051
  `trips.rerun_queue`; `telemetry.ingest_batch` queues a vehicle-day when a batch lands at or before the engine
  cursor (rule 9, no signature or return change); new `trips.rerun_work_list`, `rerun_window`, `rerun_positions` and
  `rerun_apply` for `rada_worker`. New hints `rerun_none`, `rerun_not_ready`, `rerun_stale`, `engine_moved`,
  `outside_window`; existing hints gain the new procedures in `errors.md`.
- 2026-11-02 night (db-owner-4; the user's option (b) for `tracker_silent`, worker-4's spec): `alerts.job_tracker_silent`
  gains `p_parked_for interval default '3 hours'`, last, so a call naming only the first two keeps working. A
  vehicle whose latest fix has ignition off or unknown uses it in place of `p_silent_for`, for the silence and the
  link's age; the body names the window that applied and the payload gains `ignition`. New hint `parked_invalid`.
  Signature `(interval, integer)` becomes `(interval, integer, interval)`: the old function is dropped and the grant
  moves with it.
- 2026-11-02 (db-owner-4; trips-engineer-3's build item): `trips.rerun_window`'s `from_at` steps past a trip closed by
  `gap` or `stale` to the quiet end before it, so the commonest late record, a tracker going dark mid-trip, rebuilds
  that trip; the start of the operating day counts only when no stored trip spans it. Body only, no signature change.
- 2026-11-02 night (db-owner-3; the user's YES in db-owner-4's session): `trips.rerun_apply` also places the
  vehicle's unmatched payments with no trip and a `trans_time` in (`p_from_at` - `p_stage`, `p_until`] by the inbox
  rule, so a fare left unmatched because its trip came late is matched to the rebuilt trip. `rematched` counts them
  with the gone trips' fares; the audit row adds `from_unmatched`. Body only, no signature change.
- 2026-11-02 (db-owner-4; trips-engineer-4's item, for the re-run worker job): new
  `trips.rerun_attempt_failed(uuid, date) returns void` for `rada_worker`, as `trips.engine_attempt_failed`: a row
  whose re-run failed for a reason of its own goes to the back of `rerun_work_list` (only `queued_at` moves). A new
  function and grant; no other signature changes.
- 2026-11-02 night (db-owner-3; adapters-3's item for ops-and-security-4, shape agreed with adapters-4): migration
  0052 adds `payments.inbox.door_shortcode`. `payments.inbox_append` gains `p_door_shortcode text default null`
  (RD400 `door_invalid`; grant now `(text, bytea, jsonb, text, text)`, the old 4-argument function is dropped).
  `payments.inbox_mark_parsed` now returns text, `parsed` or `mismatch`: a door row whose parsed shortcode differs
  is marked mismatch / `shortcode_mismatch` through `inbox_mark_mismatch` and its high alert, nothing raised.
- 2026-11-02 night: engine version 2's closes (the state-machine study, approved by the user in trips-engineer-3's
  session). Migration 0053 adds `trips.trips.reasons text[] not null default '{}'` and replaces the close-reason
  check with one per engine version (`trips_close_reason_known`, `trips_reasons_known`, `trips_v2_status_says_why`).
  `engine_apply`, `history_apply` and `rerun_apply` accept `p_engine_version` 1 or 2 only (any other was accepted
  and is now `RD400 trips_invalid`), version 2's closes `returned_to_origin`, `off_route_end` and `timeout`, and each
  trip's `reasons`, checked by the new internal `trips.trip_reasons`. `trips.is_paid_run` adds
  `returned_to_origin`. No signature or grant change. `reasons` is not on `trips.trip_t` or the reads yet.
- 2026-11-02 night (db-owner-3; the state-machine study's item 2, approved by the user in trips-engineer-3's session):
  migration 0054 adds `trips.engine_thresholds` (append-only, one row per version, wide range checks, version 1 the
  study's values) and the staff permission `engine_thresholds` (super only; `rada.identity.policy` and its matrix test
  mirror it). New `trips.thresholds_active()` (rada_worker), `trips.thresholds_set` and `trips.thresholds_list`
  (rada_api), granted once app's store wrapped them (stepped landing). New hints `thresholds_stale`, `thresholds_invalid`, `thresholds_immutable`. New functions only, no
  existing signature changed. Nothing is re-run on a change yet: a re-run window ends at the live point, not the day's
  end, so a day-bounded window comes first.
- 2026-11-02 night (db-owner-3; adapters-3's item (5) step 1, for app's `reconcile` in `rada/trips/rerun.py`):
  `trips.rerun_window`'s `trips` gains `ended_at` on each stored trip (`[{id, started_at, ended_at}]`). Body only, no
  signature or grant change. rerun_apply still refuses a kept trip whose start moved; step 2 is not built.
- 2026-11-02 night (db-owner-3; items (3) and (4a) of the state-machine build): migration 0055 adds nullable
  `threshold_version`, `departure_odometer_m`, `arrival_odometer_m`, `km_source`, `checkpoints_passed` and
  `checkpoints_total` to `trips.trips`, and the table `trips.trip_events`. The three writers read them per trip as
  optional keys through `trips.trip_details_apply`. Body only, no signature or grant change. Not yet on the reads
  (`trips.trip_t`): that return-column change is stepped with app, together with `reasons`.
- 2026-11-02 night (db-owner-4 wrote, db-owner-3 tested; item (4b) of the state-machine build): migration 0056 adds
  `trips.excursions`, and `trips.engine_apply`, `trips.history_apply` and `trips.rerun_apply` gain
  `p_excursions jsonb default '[]'` as their last parameter, written through `trips.excursions_apply` (not granted;
  RD400 `excursions_invalid`). A signature change: grants.sql and tests/core/grants.sql name the new signatures, and
  the old overloads are dropped. App's calls without it keep working through the default.
- 2026-11-02 night (db-owner-3, stepped with app: trips-engineer-4 named the pending columns in test_store first):
  `trips.trip_t` gains `reasons text[]`, `threshold_version integer`, `departure_odometer_m bigint`,
  `arrival_odometer_m bigint`, `km_source text`, `checkpoints_passed smallint` and `checkpoints_total smallint`,
  appended after `close_reason`; `trips.trip_row` fills them, so `list_for_day`, `trip_get` and `live_for_tenant`
  return them. No signature or grant change. Events stay off `trip_t`.
- 2026-11-02 night (db-owner-4 drafted, worker-4 landed; adapters-4's back-fill): migration 0057 adds
  `trips.rerun_queue.day_bounded`. New `trips.rerun_back_fill(p_actor, p_days default 28)` for `rada_api` (RD400
  `days_invalid`), through the ungranted `trips.rerun_enqueue_days`. `trips.thresholds_set` queues the last 28 days when
  it writes a version (audit `requeued`); `trips.rerun_window` ends a day-bounded row's window with its day;
  `telemetry.ingest_batch` makes a row it bumps unbounded; `trips.rerun_apply` queues the next day again when a
  day-bounded rebuild's last trip closes as `gap`. Body only for the existing procs, no signature or grant change
  there. Hold: the thresholds_set hook does not deploy before the worker's engine version 2 switch (compose.py).
- 2026-11-02 night (db-owner-3 from db-owner-4's draft; adapters-3's item (5) step 2, for app's `reconcile` in `rada/trips/rerun.py`):
  `trips.rerun_apply` moves a kept trip's start, end and operating day by `id` instead of refusing it
  (`trips_invalid` no longer covers a moved start), places again the matched payments a move leaves outside
  the trip, and refuses a rebuilt trip landing on another trip's start, a gone one's included, with
  `RD409 rerun_stale` rather than a unique-key error. Body only, no signature or grant change.
- 2026-11-02 night (db-owner-4; the backlog gap's option (a), db-owner-3's default under the user's 15-minute rule):
  `payments.job_process_inbox` places a fare that expired `unmatched` "no trip data for that time" once its
  vehicle's cursor is `p_settle` past it; with no trip found only its reason changes, to "no trip around that time",
  uncounted, so it is never taken again. Migration 0058 adds the partial index `payments_expired_loose`. Body and index
  only, no signature, grant or return change.
- 2026-11-02 night (db-owner-4; Stage B, trips-engineer-4's build item on the user's "go ahead with Stage B"):
  migration 0059 adds `fleet.zone_routes` and `fleet.zone_route_checkpoints`, children of a published zone set, with
  `zone_sets.origin` `routes`. New for rada_worker, granted when app wraps them: `fleet.zone_routes_auto_publish`,
  `fleet.route_learning_tenants`, `trips.route_learning_trips`. `trips.rerun_window` and `trips.history_plan` return a
  last column `routes`; `fleet.zone_set_for_engine` takes it when app's `EngineZones` does. Both zone publishes carry
  the routes onto their new set. `trips.rerun_enqueue_days` (no grant) takes an optional tenant. New hints
  `zone_routes_invalid`, `routes_stale`.
- 2026-11-03 (db-owner-6; Stage B, trips-engineer-3's item, app side by trips-engineer-6): `fleet.zone_set_for_engine`
  returns a last column `routes jsonb` (`fleet.zone_routes_json` of the set), so it is dropped and recreated; the
  rada_worker grant is unchanged. `EngineZones.routes` reads it. `trips.history_plan` and `trips.rerun_window` take
  their routes from that column; body only, same output. With db-owner-5's wrappers in `rada/fleet/jobs.py` and
  `rada/trips/engine_store.py`, rada_worker is granted `fleet.route_learning_tenants`,
  `fleet.zone_routes_auto_publish` and `trips.route_learning_trips`.
- 2026-11-03 (db-owner-6; ops-and-security-5's Stage B review, two Lows): in 0059, a zone's and a route's tenant is
  its zone set's and a checkpoint's is its route's, each by a composite foreign key (`fleet.zone_sets` and
  `fleet.zone_routes` gain `unique (id, tenant_id)`), so row security can never show a row to another tenant.
  `fleet.zone_set_auto_publish` and `fleet.zone_routes_auto_publish` refuse a tenant that is not active with
  `RD404 tenant_not_found`. No signature, grant or return change.
- 2026-11-03 (db-owner-6; worker-5's BOARD request "payments sweeper: no attempt count", trips-engineer-3's item, app
  side by adapters-5): migration 0060 adds `payments.inbox.swept_at`. New for rada_worker, granted now:
  `payments.inbox_sweep_failed(p_inbox bigint) returns void`. `payments.inbox_stuck_list` orders by
  `coalesce(swept_at, received_at), id`; its filter, signature and return columns are unchanged.
- 2026-11-03 (db-owner-6; the checkpoint map, adapters-6's design (A) approved by the user, P1 of status-app.md):
  migration 0061 adds `trips.trip_checkpoints` (a judged trip's route checkpoints, a snapshot), whose tenant is its
  trip's by a composite key (`trips.trips` gains `unique (id, tenant_id)`). The three writers accept the optional
  key `checkpoints` through `trips.trip_details_apply`; absent or null clears the rows, so today's callers are
  unchanged. Body only, no signature, grant or return change. `trips_invalid` covers a malformed checkpoint, and a
  `passed_at` of `infinity`, which lies outside even a live trip.
- 2026-11-03 (db-owner-5; the checkpoint map, adapters-6's design (A) approved by the user, P2 of status-app.md):
  new for rada_api, `trips.trip_checkpoints_get(p_actor uuid, p_tenant uuid, p_trip uuid) returns table(idx
  smallint, lat double precision, lon double precision, passed_at timestamptz, counted boolean)`, granted in step
  with app's service call. `trips.trip_get`'s access check moves into the helper `trips.visible_trip`, which both
  reads call; its signature, return and answers are unchanged.
- 2026-11-05 (learning sprint, migration 0062): `fleet.zone_set_for_engine` zones carry `kind`; excursions take
  `kind` and `loops`; `fleet.zones.kind` and `fleet.place_cache` hold the service kinds. New: procs 088
  (`trips.engine_version_for`, `trips.engine_version_set`) and 090 (noise visibility and `trips.noise_runs_for_day`).
- 2026-11-05 (every list, numbered pages): `devices.list_devices` takes `q` and `offset` and is always in imei order, no
  longer most recently heard first; `install.jobs_list` takes `q` and `offset`, and its order is settled by the id. New for
  rada_api: `tenancy.tenants_count`, `identity.users_count`, `devices.devices_count`, `install.jobs_count`,
  `payments.unmatched_count`, `payments.hesabu_count`.
  `payments.unmatched_list` gains `p_offset` and `p_q`, and `payments.hesabu` gains `p_limit`, `p_offset` and `p_q`, all
  defaulted and at the end, so positional callers stay valid; the old signatures are dropped at the head of
  `procs/payments/060_reads.sql` and the grants move with them. A search is `core.search_term`.
- 2026-11-06 (zones before they are published): new for rada_worker, `fleet.zone_set_auto_preview`. New SQLSTATE
  `RD001` and hint `preview_undone`, which never leave that procedure.
- 2026-11-06 (stable night labels): `fleet.auto_zones_list` gains a last column, `name`. Its old signature is dropped at
  the head of its definition in `procs/fleet/216_auto_zones.sql`; the grant is unchanged.
- 2026-11-08 (SIM read from every tracker, flag only): `devices.attest_sim` no longer quarantines on a mismatch; it
  records the reported ICCID, audits and emits `device.attestation_failed`, and returns `false` as before. Signature
  and grants are unchanged. The listener now calls it once per session from the `getimeiccid` reply.
- 2026-11-12 (Sprint N, migration 0063, route norms): `trips.engine_thresholds` gains `norm_band_hours smallint[]`
  (1 to 8 strictly ascending start hours 0..23, `trips.band_hours_ok`) and `norm_min_trips integer` (1..1000), seeded
  `{5,10,16,20}` and 5 on every existing version; `trips.thresholds_set` takes both, and `trips.thresholds_active` and
  `trips.thresholds_list` return them as their last two columns. New table `trips.route_norms` (per tenant, keyed by
  route key and band start hour, under RLS like every tenant table). New procs in `procs/trips/095_route_norms.sql`:
  for rada_worker `trips.route_norm_trips` and `trips.route_norms_apply`; for rada_api `trips.route_norms_for`. New
  hints `norms_invalid` and `route_key_invalid`.
- 2026-11-14 (engine 3 trips were refused, migration 0064): `trips.trip_reasons`, and so `engine_apply`,
  `history_apply` and `rerun_apply`, accept `p_engine_version` 3 under version 2's rules; any version other than 1, 2
  or 3 is refused as before. The trips table's checks take version 3 the same way, and `trips_v2_status_says_why` is
  renamed `trips_status_says_why`. Their signatures and grants are unchanged. `trips.engine_states` gains
  `behind_alerted_at timestamptz`, written only by the new `trips.job_engine_behind(interval, integer)` for
  rada_worker (`procs/trips/097_job_engine_behind.sql`), which raises the `trip_engine_behind` high security alert
  once per stall when a vehicle's first unconsumed position was received more than 30 minutes ago.
- 2026-11-14 (late records re-run under engine 2 for every tenant): `trips.rerun_work_list` also returns
  `tenant_id`, the vehicle's tenant, so the worker re-runs a day under that tenant's engine. Its arguments and grant
  are unchanged; `procs/trips/070_rerun.sql` drops the old function first when its result lacks `tenant_id`.
- 2026-11-22 (records correction, after the SIMs of 354002395012527 and 354002395012717 were found crossed at
  fitting and fixed by hand on prod): new for rada_api `devices.correct_records(uuid, jsonb, text)` in
  `procs/devices/270_correct_records.sql`, staff `inventory_edit`, guarded by the values the clerk read and audited
  `devices.records_corrected` per tracker. No migration and no other signature, grant or return change. New hints
  `corrections_invalid` (RD400) and `records_changed` (RD409); it also raises `reason_invalid`, `iccid_invalid`,
  `plate_invalid`, `device_unknown` and `iccid_in_use`.
- 2026-11-23 (push notifications beside SMS): migration `0067_push_tokens.sql` adds `identity.push_tokens` (one Expo
  token per mobile device), allows `push` in `alerts.notifications.channel` and adds `push_device_id`. New for
  rada_api `identity.push_token_set(uuid, uuid, text)` and `identity.push_token_clear(uuid, uuid)`; new for
  rada_worker `identity.push_token_disable(text, text)`, `alerts.push_receipts_due(integer)` and
  `alerts.push_receipt_record(text, text, text)`. `alerts.notify_members` also queues a `push` row for a recipient
  who holds a live token, so its count can include push rows; `alerts.notification_claim_batch` returns the token
  as a push row's `destination`, or fails the row `no_push_token`. No other signature, grant or return change. New
  hints `token_invalid` (RD400) and `not_mobile_session` (RD403); new error code `no_push_token`.
- 2026-11-23 (push follows the phone's session): `alerts.notify_members` queued a `push` row for a member whose only
  phone held a live token but no live mobile session (signed out, signed out everywhere, a reused refresh token, a
  disabled user enabled again, the last membership removed, expiry), and the claim then failed it `no_push_token`.
  It now queues push only where the claim would send it: both read the new internal
  `identity.push_destination(uuid)` in `procs/identity/296_push_destination.sql`, so such a member gets the SMS
  alone. Tokens are kept, so signing in on that phone again brings push back. No migration and no signature, grant,
  return or hint change; `notify_members` counts one row fewer for such a member.
- 2026-11-24 (owner app alerts, migration 0069): the alert rules' thresholds are staff data on `alerts.settings`
  with their own version (seeded with the worker's former 30 and 180 minutes), read by the worker through the new
  rada_worker `alerts.rules_current()` and set through the new rada_api `alerts.rules_get(uuid)` and
  `alerts.rules_set(uuid, integer, jsonb)`; the worker's `RADA_WORKER_TRACKER_SILENT_MINUTES` and
  `RADA_WORKER_TRACKER_PARKED_MINUTES` are gone. New rada_worker `alerts.job_idle_at_terminus(integer)`, raising and
  resolving `idle_at_terminus`, with the SMS wording `alert.idle_at_terminus`. New tables `alerts.switchable_kinds`
  and `alerts.member_muted` (tenant RLS) behind the new rada_api `alerts.preferences_get(uuid, uuid)` and
  `alerts.preferences_set(uuid, uuid, jsonb)`; `alerts.notify_members` leaves out a member who turned the alert's
  kind off, the claim fails such a queued row `recipient_muted`, and `alerts.list_for_tenant` leaves those kinds out
  of the member's list. `alerts.job_tracker_silent` adds `since` to its payload. No change to an existing
  signature, grant or return. New hints `rules_invalid`, `preferences_invalid` (RD400) and `rules_stale` (RD409);
  new error code `recipient_muted`.
- 2026-11-25 (account deletion from the apps): migration `0071_deletion_requests.sql` adds
  `identity.deletion_requests` (one open request per person, kept after the erasure). New for rada_api
  `identity.deletion_request_open(uuid, text)` and `identity.deletion_request_get(uuid)`. No other signature, grant
  or return change. New hint `reason_invalid` (RD400) on this path; `not_mobile_user` (RD403) reused.
- 2026-11-25 (staff deletion queue): migration `0072_deletion_erasure.sql` replaces the users check that a person
  has a phone or an email with `users_reachable`, which also allows neither on a disabled account. New for rada_api
  `identity.deletion_requests_list(uuid, timestamptz, uuid, integer)`, `identity.deletion_request_complete(uuid,
  uuid)` and `identity.deletion_request_decline(uuid, uuid, text)`. No other signature, grant or return change. New
  hints `deletion_request_not_found` (RD404), `deletion_request_state` and `sole_owner` (RD409); `limit_invalid` and
  `reason_invalid` (RD400) reused.
- 2026-11-25 (review account phone auto-approve): migration `0073_phone_auto_approvals.sql` adds
  `identity.phone_auto_approvals`. New for rada_api `identity.phone_auto_approve_set(uuid, uuid, timestamptz)`,
  `identity.phone_auto_approve_clear(uuid, uuid)` and `identity.phone_auto_approvals_list(uuid)`.
  `identity.pin_device_register` keeps its signature and return values: with an in-date switch a technician's second
  phone is `active` instead of `pending` and their other phones are locked and signed out. New audits
  `identity.phone_auto_approve_set`, `identity.phone_auto_approve_cleared` and `identity.device_auto_approved`. Hints
  `until_invalid` (RD400), `technician_unknown` (RD404) and `user_disabled` (RD409) reused.
- 2026-11-27 (multi-role users): migration `0075_user_roles.sql` adds `identity.user_roles(user_id, kind, role)`,
  backfilled from `users.kind`/`staff_role` and kept in step by a trigger on `identity.users`; `users.kind` and
  `staff_role` stay as the legacy primary role and no longer gate (checks `users_role_by_kind` and
  `users_password_only_staff` dropped). Staff gates (`assert_staff`, `staff_has`, `tenancy.assert_member`'s support-grant
  branch) read the staff row of `user_roles` through `identity.staff_role_of`; `actor_kind` still returns the legacy kind.
  New for rada_api `identity.user_permissions(uuid) returns setof text` (staff and technician roles by matrix role, an
  owner_user's by the role of each active membership). `identity.user_t`, `identity.actor_t` gain `roles text[]` (kinds
  held); `identity.user_contact` returns a fifth column `roles text[]` (dropped and recreated). `session_get_actor`'s
  `staff_role` is the `user_roles` staff role when held, else the legacy value. `email_otp_issue` and `email_otp_verify`
  no longer filter on kind: any active user with the email. `user_create` also writes the `user_roles` row.
- 2026-11-27 (tenant owner display fields): `tenancy.tenant_t` gains `owner_name text` and `owner_phone text` as its last two attributes, filled by `tenancy.tenant_row` through a left join, so a tenant without an active owner membership still lists with nulls. No signature or grant change.
- 2026-12-03 (named stages, migration 0079): `fleet.named_stages`, `fleet.named_stage_versions`, `fleet.stage_suggestions` and `fleet.stage_name_settings`; types `fleet.named_stage_t` and `fleet.stage_suggestion_t`; the procedures of the "Named stages" section for `rada_api` and `fleet.named_stages_active` for `rada_worker`. `identity.user_merge` moves the new user references.
- 2026-12-04 (rules preview, migration 0081): tables `trips.rules_proposals`, `trips.rules_previews` and `trips.rules_preview_trips`; for rada_worker `trips.rules_proposal_active`, `trips.rules_preview_tenants` and `trips.rules_preview_save`; for rada_api `trips.rules_preview_latest`, `trips.rules_preview_days` and `trips.rules_preview_day` (`procs/trips/098_rules_preview.sql`). New hint `preview_invalid` (RD400); `limit_invalid` reused. No other signature, grant or return change.
- 2026-12-04 (rules preview like for like, migration 0082): `trips.rules_preview_trips.side` gains `current` and the
  table gains `zone_set_version`; `trips.rules_previews` gains `compares_current`. `trips.rules_preview_save` takes
  the current and proposed sides in `p_trips`, each with a `side`. `trips.rules_preview_days` returns
  `built_zone_sets`, `current_trips`, `current_done` and `current_km` (dropped and recreated). The reads and
  `trips.rules_preview_tenants` count only `compares_current` previews. No signature or grant change.
- 2026-12-04 (turn or wait, migration 0083): table `trips.rules_proposal_termini` and proposal 2; for rada_worker
  `trips.rules_proposal_termini` (`procs/trips/098_rules_preview.sql`). No other signature, grant or return change.
- 2026-12-04 (proposal 3's termini, migration 0085): 0084's copy of proposal 2's termini ran under forced RLS with no
  fleet set and copied none; 0085 copies them with `app.bypass_rls` on for its own transaction and keeps a fleet's
  proposal 3 terminus of the same name. A migration that reads tenant rows across fleets sets `app.bypass_rls`
  itself. No signature, grant or return change.
- 2026-12-15 (an area named from the phone): `fleet.zone_publish_one` for rada_api, and the internal
  `fleet.zone_set_release`, `fleet.zone_shape_check` and `fleet.night_spot_meets` it shares with
  `fleet.zone_set_publish`, `fleet.zone_upsert` and `fleet.auto_zones_fill`, whose behaviour is unchanged. New hint
  `zone_name_taken` (RD409). No migration.
- 2026-12-15 (a place's names, migration 0097): `fleet.zones` and `fleet.zone_overrides` gain `aliases`, `fleet.zone_t`
  its last attribute `aliases`, and each zone of `fleet.zone_set_for_engine` `aliases`. New `fleet.zone_names_set` for
  rada_api and hint `zone_names_changed`. `zone_name_taken` now counts other names too. Every publish and the draft copy
  keep the other names, and the routes of a renamed place are carried (`fleet.zone_route_end`). An automatic place where a
  vehicle sleeps stays of kind `night` when the owner edits it. The trip engines read a saved state in the names of the
  set they run on (`rada/trips/renames.py`), so a trip open across a rename, from the phone, the web or the worker, keeps
  its origin.
- 2026-12-15: no limit on super admins, by the user's decision. `identity.user_create`, `identity.user_role_grant`,
  `identity.staff_role_set` and `identity.user_set_status` no longer raise `super_admin_cap` (RD409). One active super
  always remains (`last_super`). No signature, grant or return change.
- 2026-12-17: `identity.email_otp_issue` allows 10 codes an hour per email (was 3), by the user's decision. The per-ip
  limit stays 20. `otp_send_email` in `rada/api/security/ratelimit.py` carries the same number. No signature, grant or
  return change.
- 2026-12-17 (every km driven): `reports.day_summary` returns `km_m` before `mpesa_linked` (dropped and recreated),
  so the database lands before the app. New, granted to no role, `trips.odometer_refill`, and the internal
  `trips.odometer_tally` it shares with `trips.odometer_advance`, which now judges 150 km/h over at least 5 seconds. No
  migration and no grant change.
- 2026-12-17 (the tracker lost power, the user's yes): migration 0098 adds `alerts.settings.tracker_power_lost_volts`
  (6). `alerts.rules_get`, `rules_current` and `rules_set` return it after `tracker_parked_minutes` (dropped and
  recreated), and `rules_set` needs it in `p_rules`, so the database, the API, the worker and the office site land
  together. `alerts.job_tracker_silent` starts the body with `The tracker lost power.` and adds `reason` and `power_mv`
  to the payload when the last report was under it. No signature or grant change; no new hint.
- 2026-12-18 (km per trip, the user's yes): migration 0099 adds `trips.vehicle_days.paid_distance_m`, the closed
  paid runs' distance, kept by `trips.vehicle_days_apply()`, backfilled from `trips.trips`, never above
  `distance_m`, and checked by `job_invariants`' `vehicle_day_totals`. `reports.fleet_day_t` gains `trip_km_m` as its
  last attribute; `reports.fleet_days` returns it, and `reports.vehicle_day_figures` returns it after `km_source`
  (dropped and recreated). The API and the apps land with it. No grant change; no new hint.
