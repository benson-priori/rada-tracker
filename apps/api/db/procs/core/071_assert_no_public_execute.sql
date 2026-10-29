-- core.assert_no_public_execute: refuse a database where PUBLIC can execute any function in the Rada schemas.
-- Callers: the restore drill (rada.ops.drills.RESTORE_CHECKS) and docs/runbooks/restore.md section D, on a restored
-- copy, as rada_owner or an admin holding it. No process role. Not in post_migrate.sql: a function a migration adds
-- is executable by PUBLIC until grants.sql re-runs at the end of the same migrate.
-- Parameters: none.
-- Raises: P0001 when any function in the Rada schemas is executable by PUBLIC; the message gives the count, the first
-- such function by signature, and names the restore runbook.
-- Invariants: process roles hold only what db/grants.sql grants, and grants.sql revokes every function from PUBLIC.
-- A restore without privileges (pg_restore --no-privileges, or a dump made with it) brings back PostgreSQL's default
-- EXECUTE for PUBLIC on every function, so any login could call internal and security-definer procedures past their
-- grants. db/tests/core/grants.sql asserts the same on a migrated database; this lets the drill assert it on a copy.
create or replace function core.assert_no_public_execute()
returns void
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_schemas text[] := array['core', 'audit', 'identity', 'tenancy', 'devices', 'install', 'fleet', 'telemetry',
                              'trips', 'payments', 'alerts', 'billing', 'reports'];
    v_open bigint;
    v_first text;
begin
    select count(*), min(p.oid::regprocedure::text) into v_open, v_first
    from pg_proc p join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = any (v_schemas) and has_function_privilege('public', p.oid, 'execute');
    if v_open > 0 then
        raise exception '% functions in the Rada schemas are executable by PUBLIC (first: %), so any login could call them past their grants; this copy was restored without privileges (docs/runbooks/restore.md)', v_open, v_first;
    end if;
end $$;
