-- trips.engine_version_for: which engine builds a tenant's trips.
-- Callers: rada_worker (the trip runner, once per pass, so every batch of the pass uses one engine; the learning
-- job, so routes are learned by the engine that builds the tenant's trips).
-- Parameters: p_tenant.
-- Raises: nothing; an unknown tenant answers 2, the version in force everywhere until someone switches a tenant.
-- Invariants: a tenant with no row in trips.tenant_engine is on version 2, so the table starting empty (0062) is
-- what keeps version 3 off after a deploy. Null is never returned.
create or replace function trips.engine_version_for(p_tenant uuid)
returns integer
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
declare
    v_version integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    select e.engine_version into v_version from trips.tenant_engine e where e.tenant_id = p_tenant;
    return coalesce(v_version, 2);
end $$;

-- trips.engine_version_set: a staff super moves one tenant between engine versions 2 and 3, or back.
-- Callers: rada_api (staff with engine_thresholds).
-- Parameters: p_actor, p_tenant, p_version (2 or 3).
-- Returns the version now in force for that tenant.
-- Raises: RD403 from identity.assert_staff; RD400 engine_version_invalid; RD404 tenant_not_found.
-- Invariants:
--  1. One row per tenant, so setting the same version twice is the same as setting it once.
--  2. Setting version 2 keeps the row rather than deleting it, so the audit trail and the screen both show that this
--     tenant was looked at and is deliberately on 2.
--  3. Audited with the old and the new version. The trips already built are not rebuilt here: a re-run is its own
--     call (trips.rerun_enqueue_days), so a switch can be watched before anything is rewritten.
create or replace function trips.engine_version_set(p_actor uuid, p_tenant uuid, p_version integer)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_old integer;
begin
    perform identity.assert_staff(p_actor, 'engine_thresholds');
    if p_version is null or p_version not in (2, 3) then
        raise exception 'the engine version is 2 or 3' using errcode = 'RD400', hint = 'engine_version_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    if p_tenant is null or not exists (select 1 from tenancy.tenants t where t.id = p_tenant) then
        raise exception 'no such tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    select e.engine_version into v_old from trips.tenant_engine e where e.tenant_id = p_tenant for update;
    insert into trips.tenant_engine as e(tenant_id, engine_version, updated_by)
    values (p_tenant, p_version, p_actor)
    on conflict (tenant_id) do update
        set engine_version = excluded.engine_version, updated_at = now(), updated_by = excluded.updated_by;
    perform audit.record(p_actor, p_tenant, 'trips.engine_version_set',
                         jsonb_build_object('old', coalesce(v_old, 2), 'new', p_version));
    return p_version;
end $$;
