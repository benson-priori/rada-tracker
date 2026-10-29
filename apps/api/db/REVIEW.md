# Reviewing changes under `db/`

Apply this checklist to every change. The reviewer needs no application context: the SQL, the tests
and `db/CONTRACT.md` are the whole story. A change is not mergeable with an unchecked item unless the
PR says why.

## Layout and process

- [ ] Schema changes are a new `db/migrations/NNNN_name.sql`; no previously merged migration was edited
      (the migrator checks checksums and refuses).
- [ ] One procedure per file under `db/procs/<schema>/NNN_<name>.sql`, header comment with: purpose,
      callers (roles), parameters, raised codes, invariants protected. No other comments in code.
- [ ] The migration leaves the **previous release working**. `deploy.sh` applies migrations before it switches
      the symlink, and a failed readiness gate rolls the code back while the schema stays forward, so a drop or
      a rename must wait one release behind an additive change (`fn_v2` for functions, a new column before the
      old one goes).
- [ ] Published signatures are unchanged; a changed signature is a new name (`fn_v2`) and the old one
      is dropped only one release later. `db/CONTRACT.md` updated in the same change.
- [ ] Every new hint is in `db/errors.md` and asserted by a test.
- [ ] `db/grants.sql` lists every procedure a role may execute and `db/tests/core/grants.sql` was
      updated with the same list (the test is the independent copy; the two must agree).
- [ ] Composite types in `db/types/` only gained attributes at the end.
- [ ] No secrets, hostnames or credentials anywhere under `db/`.

## Procedure shape

- [ ] `security definer`, `set search_path = pg_catalog, <schema>`; every other schema object is
      referenced schema-qualified. Pure functions (no table access) may be `security invoker` with
      `set search_path = pg_catalog`.
- [ ] Functions that call functions in other schemas are `language plpgsql` (SQL-language bodies are
      validated at creation, and the repeatable files apply in one transaction in path order); a body that
      calls only its own schema, or nothing, may be `language sql`. `radactl db lint` reports a sql body
      created before a function it calls.
- [ ] Commands take `p_actor uuid` and `p_tenant uuid` first. Membership or staff permission is asserted
      inside via `tenancy.assert_member` / `identity.assert_staff`; the caller's tenant is never trusted.
- [ ] RLS context is set at entry by the assert call (or explicitly for machine and worker paths):
      `app.tenant_id` and `app.bypass_rls`. `set_config(..., true)` lasts for the transaction, so a
      procedure never relies on the context a previous call left behind. A function-level `SET` of
      these parameters is not an option: PostgreSQL only lets superusers attach custom parameters to a
      function, and the migrator runs as `rada_owner`. `db/tests/core/conventions.sql` lists every
      security-definer function that touches no tenant table; any other must set its context.
- [ ] No dynamic SQL. A file containing `EXECUTE` carries `-- dynamic-sql-reviewed-by: <name>`,
      builds identifiers only with `format('%I')` from values the procedure computed itself, and the
      reviewer re-reads that file line by line.
- [ ] Object ids the actor may not see raise `RD404`; permission problems on visible objects raise `RD403`.
- [ ] Every actor-driven mutation calls `audit.record(p_actor, p_tenant, what, meta)` in the same
      transaction. Machine paths (listener ingest, worker jobs) are exempt only when their input is
      itself an append-only record; say so in the header.
- [ ] Other modules learn about changes through `core.events_append`, never by calling into this
      module's tables.
- [ ] Idempotent on retry: a repeated call after a lost connection does not double-apply (unique keys
      with `on conflict`, status guards in `update ... where status = ...`).
- [ ] Concurrency: money, state machines and counters use `select ... for update` or a unique index as
      the arbiter; no check-then-act without a lock.
- [ ] Input is validated before use (length, charset, ranges, jsonb shape) and rejected with a typed error.
- [ ] Money is integer cents; timestamps are `timestamptz`; operating day via `core.operating_day`.

## Tables

- [ ] Tenant-owned tables carry `tenant_id`, `enable row level security` and `force row level security`,
      and a policy in `db/policies/<schema>.sql` that reads `app.tenant_id` / `app.bypass_rls`.
- [ ] Every predicate a procedure uses has an index, and the hot ones are proven by an `EXPLAIN`
      assertion in pgTAP (`tap.explain_text`).
- [ ] A foreign key between tenant tables is fine, but remember that **a restore must run as a role that
      bypasses row level security**. PostgreSQL refuses to validate a constraint whose referenced table is
      subject to RLS for the restoring role, and `pg_restore` then drops it silently. The restore runbook's
      first check is that role, and the drill compares the restored constraints against the dump (ADR-0025).
- [ ] `rada_owner` and the process roles never hold `BYPASSRLS`, `SUPERUSER`, `CREATEROLE` or `CREATEDB`: every
      security-definer procedure runs as `rada_owner`, so the attribute would switch RLS off inside all of them.
      The restore role is a separate login role. `db/tests/core/grants.sql` asserts it.
- [ ] Append-only tables have the immutability trigger (`audit.block_change` pattern) or no update path.
- [ ] High-volume tables are partitioned by time with retention and a partition job; unique keys
      include the partition key.
- [ ] Check constraints encode the state machine's vocabulary; transitions are enforced in procedures.

## Tests (pgTAP, `db/tests/<schema>/`)

- [ ] Happy path.
- [ ] Wrong tenant (member of another tenant gets `RD404`/`RD403` as documented, and sees no rows).
- [ ] Wrong role (`has_function_privilege` false; call as the wrong process role fails with 42501).
- [ ] Every raised code (`tap.throws_hint` for SQLSTATE and hint).
- [ ] Retry: the same call twice leaves one row / one transition.
- [ ] RLS: as `rada_owner` with `app.tenant_id` set, only that tenant's rows are visible.
- [ ] `radactl db test` and `pytest -q` are green.

## ADR

- [ ] A non-obvious choice (partitioning, key types, jsonb versus columns, trigger versus procedure,
      bypass rules) has an ADR in `docs/adr/` ending with a "Fool pass" subsection.
