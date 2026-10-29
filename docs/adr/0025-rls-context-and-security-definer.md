# ADR-0025: Row level security context inside security-definer procedures

## Status

Accepted, 2026-10-16.

## Context

Every tenant-owned table carries `tenant_id` with `force row level security`, so even `rada_owner`, which
owns the tables and runs every `security definer` procedure, is subject to the policies. Procedures need
two kinds of context: a tenant context for actor-driven work (only that tenant's rows) and a bypass
context for machine and staff work (the listener does not know a device's tenant before it reads the
device row; staff act across tenants). The context has to be set from inside the procedure, after
membership or staff permission has been verified, and must not leak into the next call.

## Decision

- Policies read two custom parameters: `app.bypass_rls` (`'on'` lifts tenant isolation) and
  `app.tenant_id` (the tenant whose rows are visible). A policy is `using (bypass or tenant_id = ctx)`
  with the same `with check`; `audit.log` additionally lets rows with a null tenant pass, because an
  `INSERT ... RETURNING` is checked against the `using` clause too and global audit rows are written from
  every context.
- `tenancy.assert_member` sets `app.tenant_id = p_tenant` and `app.bypass_rls = 'off'` before it reads
  memberships, so even that read goes through the policy. `identity.assert_staff` sets bypass on. Machine
  and worker procedures set bypass on as their first statement.
- The context is set with `set_config(name, value, true)`, which lasts until the end of the transaction.
  Therefore every procedure establishes its own context at entry and never relies on what a previous call
  in the same transaction left behind. `db/tests/core/conventions.sql` fails for any security-definer
  PL/pgSQL procedure that neither sets the context nor calls an assert helper, against an explicit
  allowlist of procedures that touch no tenant table.
- Process roles cannot query tables, so a leaked bypass can only affect a later procedure, which resets it.

## Alternatives considered

- A function-level `SET app.bypass_rls = 'on'` clause: the context would be restored automatically when
  the procedure returns and a nested `set_config` would propagate exactly one level up, which was the
  first design and was verified to behave that way. PostgreSQL 15 and later only let a superuser attach a
  custom (placeholder) parameter to a function at `CREATE FUNCTION` time (`validate_option_array_item`
  in guc.c), and neither `rada_owner` in the migrator nor the admin user of a managed cluster is one.
  Rejected after the migration failed on it; `grant set on parameter` would fix local and CI only.
- A separate database role per tenant context: does not scale to tenants and defeats the one-pool
  design.
- Trusting the application to `SET LOCAL app.tenant_id` per request: the plan's original ADR-004, kept
  as defence in depth on the API side, but the procedures cannot rely on it because the whole point is
  that the database verifies membership itself.

## Consequences

Procedures carry one extra line; a reviewer checks it with the checklist and the conventions test
enforces it. Global audit rows are visible in a tenant context (the procedures filter by tenant anyway;
another tenant's rows are never visible). Tests of RLS run as `rada_owner`, not as the superuser, which
always bypasses policies.

## Fool pass

- "The superuser runs the tests, so the RLS assertions prove nothing." Changed: every RLS assertion runs
  under `set role rada_owner` with an explicit context, and the conventions test asserts that no rada role
  is a superuser or holds `BYPASSRLS`.
- "An audit row with a null tenant cannot be written from a tenant context." Found by the audit
  immutability test, fixed in the policy as described above; the audit immutability test now also proves
  that the owner cannot update or delete rows it can see.
- "Bypass leaks for the rest of the transaction." Accepted and bounded by the conventions test and the
  fact that process roles have no table privileges.

## Consequence found by the restore drill, 2026-10-16, and corrected the same night

`force row level security` has a cost nobody predicted: **a restore must run as a role that bypasses row level
security.** PostgreSQL refuses the validation query of a foreign key whose referenced table is subject to RLS for
the restoring role, with `ERROR: query would be affected by row-level security policy for table "devices"`. The
refusal is unconditional, not a visibility filter, so setting `app.bypass_rls = on` through `PGOPTIONS` does not
help; only a superuser or a role with `BYPASSRLS` can run it.

The effect is silent, which is the dangerous part: `pg_restore` logs the error, carries on, and leaves the
constraint out. A restore of a Rada backup as `rada_owner` came back with 22 of its 24 foreign keys, missing
`devices.commands.commands_imei_fkey` and `telemetry.latest.latest_imei_fkey`. The ops restore drill
(`radactl ops restore-drill`) is what caught it, by failing on four `pg_restore` error lines.

**First conclusion, migration 0010: drop those two foreign keys and enforce the relationship in the procedures.
That was wrong, and the fleet module disproved it within the hour.** The referenced table does not have to be
`devices.devices`. Every tenant-owned table carries forced RLS, so the rule generalises to "no foreign key may
reference any tenant table", and migration 0012 immediately tripped it three times over:
`vehicle_payment_targets -> vehicles`, `vehicle_devices -> vehicles`, `zones -> zone_sets`. Giving up referential
integrity across a schema that moves money is a far worse trade than requiring one attribute of the restore role.
The guard in `db/tests/core/conventions.sql` that had encoded the wrong rule is what failed and forced the
correction, which is the best argument for writing structural rules as tests.

**Decision, migration 0014: the foreign keys stay, and the requirement moves to the restore path.** A restore
runs as a role that bypasses RLS: locally and on a self-managed droplet that is the `postgres` superuser, which
is why the drill passes; `rada_admin` has CREATEDB and CREATEROLE but not `BYPASSRLS` and cannot grant it to
itself. On DigitalOcean managed Postgres the role is `doadmin`, documented as not a superuser, and whether it
carries `rolbypassrls` has to be measured on a real cluster. Ops has made that the first check in
`docs/runbooks/restore.md` and a provisioning item in `docs/ops/dependencies.md`, and the drill compares the
restored constraints against the dump's table of contents, so a restore that loses one fails loudly.

If that measurement comes back negative, the fallback is not to drop constraints: it is to restore in sections
with `alter table ... no force row level security` around the post-data phase, or to create a dedicated restore
role with `BYPASSRLS` at provisioning time while a superuser is still available.

Alternatives rejected: dropping `force` (it is the whole point, since procedures run as the owner and RLS would
then never apply inside them); granting `BYPASSRLS` to `rada_owner` (it would disable RLS inside every
procedure, not just during a restore).
