-- core.assert_rada_owned: refuse a database whose Rada objects are not all owned by rada_owner.
-- Callers: db/post_migrate.sql (the migrator, as rada_owner), before anything else runs there. No process role.
-- Parameters: none.
-- Raises: P0001 when any schema, function or relation (tables, partitions, views, materialized views,
-- sequences) in the Rada schemas has another owner; the message gives the count and names the restore runbook.
-- Invariants: every security-definer procedure runs as rada_owner, which holds no BYPASSRLS, so row level security
-- applies inside them (db/REVIEW.md). pg_restore --no-owner hands every object to the restoring admin, a superuser
-- or a role with BYPASSRLS, and nothing else then shows that RLS is off in every procedure; this makes such a copy
-- fail to migrate instead of going live. Ownership only: a function a migration adds is executable by PUBLIC until
-- grants.sql re-runs, and db/tests/core/grants.sql already fails on that.
create or replace function core.assert_rada_owned()
returns void
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_schemas text[] := array['core', 'audit', 'identity', 'tenancy', 'devices', 'install', 'fleet', 'telemetry',
                              'trips', 'payments', 'alerts', 'billing', 'reports'];
    v_owner oid := 'rada_owner'::regrole;
    v_wrong bigint;
begin
    select count(*) into v_wrong from (
        select n.oid from pg_namespace n
        where n.nspname = any (v_schemas) and n.nspowner <> v_owner
        union all
        select p.oid from pg_proc p join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = any (v_schemas) and p.proowner <> v_owner
        union all
        select c.oid from pg_class c join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = any (v_schemas) and c.relkind in ('r', 'p', 'v', 'm', 'S') and c.relowner <> v_owner
    ) x;
    if v_wrong > 0 then
        raise exception '% objects in the Rada schemas are not owned by rada_owner, so their procedures would run without row level security; this copy was restored without owners (docs/runbooks/restore.md)', v_wrong;
    end if;
end $$;
