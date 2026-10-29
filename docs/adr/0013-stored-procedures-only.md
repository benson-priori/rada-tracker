# ADR-0013: Stored procedures are the only data access path

## Status

Accepted, 2026-10-16. Implemented for `core`, `audit`, `identity` (foundation), `tenancy` (foundation),
`devices` and `telemetry` in `apps/api/db`.

## Context

Rada's data layer must be reviewable by database specialists with no application context, and the tenancy
and money invariants must hold even when application code is wrong or a process is compromised. Three
processes share one PostgreSQL 16 database: the listener (ingest), the API (actor-driven reads and
writes) and the worker (jobs and the outbox). The platform plan (section 4, ADR-013) fixed the direction;
this record documents the concrete rules now in force and what the first implementation changed.

## Decision

1. Every table lives in a module schema owned by `rada_owner` (NOLOGIN). The process roles
   `rada_listener`, `rada_api` and `rada_worker` hold `EXECUTE` on an explicit list in `db/grants.sql`
   and nothing else: no table privilege, no `BYPASSRLS`, no `CREATEROLE`. A migration revokes the default
   `PUBLIC EXECUTE` on every future function, so an unlisted procedure is callable by nobody.
2. Procedures are `security definer`, pin `search_path = pg_catalog, <schema>`, reference everything else
   schema-qualified, and take the acting principal and tenant as explicit parameters. Membership and
   permission are asserted inside (`tenancy.assert_member`, `identity.assert_staff`); the caller's tenant
   id is never trusted. Ids the actor may not see raise `RD404`, so they cannot be probed.
3. Errors are typed: custom SQLSTATEs `RD400 RD401 RD403 RD404 RD409 RD429` with the `hint` as the stable
   machine code, catalogued in `db/errors.md` before any procedure raises them.
4. No dynamic SQL. The migrator refuses any `procs` or `policies` file containing `EXECUTE` unless it
   carries `-- dynamic-sql-reviewed-by: <name>`; today three files carry it (partition creation,
   retention, `core.table_counts`), all building identifiers from the catalogue through `format('%I')`.
5. Signature changes ship as a new name; migrations are forward-only and checksummed; repeatable files
   (types, procs, policies, grants) re-apply in one transaction whenever any checksum changes;
   `db/post_migrate.sql` runs afterwards for idempotent housekeeping (today: partition creation).
6. Every actor-driven mutation writes `audit.record` in the same transaction. Machine paths (ingest,
   worker jobs) are exempt where their input is itself the append-only record (`telemetry.raw_packets`,
   `core.events`); the header of such a procedure says so.
7. The contract with the application is `db/CONTRACT.md` plus `db/errors.md`, published before the SQL
   is written; the consuming session reviews it before it is called done.

## Alternatives considered

- ORM or query builder with repository classes: SQL scattered through Python, not independently
  reviewable, and table-level grants far broader than needed. Rejected.
- Views with `INSTEAD OF` triggers: hides the logic in triggers, harder to test per operation. Rejected.
- Function-level `SET app.bypass_rls = ...` on each procedure instead of `set_config` in the body: cleaner
  scoping, but PostgreSQL only lets superusers attach a custom parameter to a function at creation time,
  and neither `rada_owner` nor the managed-cluster admin is one. Rejected after it failed in the migrator;
  see ADR-0025.

## Consequences

Positive: least privilege per process; one reviewable tree; invariants in one place; the application cannot
bypass tenancy; `pgTAP` tests exercise the real grants, policies and error codes, including a test that
holds an independent copy of the grant list and a conventions test that checks every function's owner,
`search_path`, RLS context and dynamic-SQL status against the catalogue.

Negative: PL/pgSQL skill is needed; deploys ship two artefacts (schema then code) that must be ordered;
some logic moves from Python tests into pgTAP; debugging spans two runtimes; a reviewer must re-read the
three signed dynamic-SQL files line by line on every change.

## Fool pass

Challenged (pre-mortem and red team on the devices and telemetry design):

- "A tenant member can send any Codec 12 command to their own tracker." True in the first design and a
  real attack: `setparam` could repoint the tracker at another server or brick it. Changed: a verb
  allowlist (`devices.command_verbs`) limits tenant actors to read-only verbs; configuration verbs are
  staff-only.
- "The rejected-connections table is a free write primitive for anyone who can open a TCP socket."
  Changed: only plausible IMEIs (1 to 20 digits) get their own row, anything else is counted under one
  bucket, and a worker job prunes by age.
- "A tracker with a broken clock ends up in a partition that retention never drops." Changed: records
  more than 60 days old are counted as rejected (the raw packet is still kept), so no row can land years in
  the past.
- "A procedure that forgets its RLS context inherits the previous call's bypass." Accepted as a residual
  risk and bounded: the conventions test fails for any security-definer procedure that neither sets the
  context nor calls an assert helper, with an explicit allowlist of procedures that touch no tenant table.
- "Procedures validated by pgTAP against the superuser prove nothing about the process roles." Changed:
  every suite exercises the real role (`set role rada_listener` and so on) for at least one call and
  asserts `42501` for the wrong role.
