-- Who sees the runs that are not trips. A noise run is recorded whatever happens; these
-- procedures decide only whether an owner's screens show it. Three layers, resolved owner > fleet > platform >
-- hidden: the platform default a staff sets for everybody, the value a staff sets for one fleet, and the owner's own
-- override for their fleet. Nothing here may be joined to a trip count, a payout or a report total: showing a loop
-- never makes it a trip.
--
-- trips.noise_kinds: the five kinds of noise run, in the order every screen lists them.
-- Callers: procedures only. Not granted.
create or replace function trips.noise_kinds()
returns table(kind text, ord integer)
language sql immutable
set search_path = pg_catalog
as $$
    select k.k, k.o::integer
    from unnest(array['loop', 'garage', 'car_wash', 'fuel', 'positioning']) with ordinality k(k, o)
$$;

-- trips.noise_shown: the resolved visibility of every kind for one tenant, with the layer that decided it.
-- Callers: procedures only (trips.noise_visibility_get, trips.noise_visibility_detail, trips.noise_runs_for_day).
-- Security invoker, so it reads under its definer caller's RLS context; the caller has set app.bypass_rls, because
-- the platform rows belong to no tenant. Not granted.
-- Parameters: p_tenant (null reads the platform layer alone, so the office panel can see it without a fleet).
-- Returns one row per kind: whether it is shown, and 'owner', 'fleet', 'platform' or 'seed'.
create or replace function trips.noise_shown(p_tenant uuid)
returns table(kind text, shown boolean, source text)
language plpgsql stable
security invoker set search_path = pg_catalog
as $$
begin
    return query
    select kk.kind,
           coalesce(ov.visible, fv.visible, pv.visible, false),
           case when ov.visible is not null then 'owner'
                when fv.visible is not null then 'fleet'
                when pv.visible is not null then 'platform'
                else 'seed' end
    from trips.noise_kinds() kk
    left join trips.noise_visibility ov
        on ov.scope = 'owner' and ov.tenant_id = p_tenant and ov.kind = kk.kind
    left join trips.noise_visibility fv
        on fv.scope = 'fleet' and fv.tenant_id = p_tenant and fv.kind = kk.kind
    left join trips.noise_visibility pv
        on pv.scope = 'platform' and pv.kind = kk.kind
    order by kk.ord;
end $$;

-- trips.noise_visibility_changes: read a p_changes object into rows, refusing anything that is not a known kind and
-- a boolean (or null where the layer allows clearing).
-- Callers: procedures only (the three setters). Not granted.
-- Parameters: p_changes (kind -> boolean, or null to clear), p_allow_null.
-- Raises: RD400 visibility_invalid.
create or replace function trips.noise_visibility_changes(p_changes jsonb, p_allow_null boolean)
returns table(kind text, visible boolean)
language plpgsql immutable
set search_path = pg_catalog
as $$
begin
    if jsonb_typeof(p_changes) is distinct from 'object'
       or exists (select 1 from jsonb_each(p_changes) c
                  where not exists (select 1 from trips.noise_kinds() k where k.kind = c.key)
                     or jsonb_typeof(c.value) <> 'boolean'
                        and not (p_allow_null and jsonb_typeof(c.value) = 'null')) then
        raise exception 'changes maps loop, garage, car_wash, fuel or positioning to %',
                        case when p_allow_null then 'true, false or null' else 'true or false' end
            using errcode = 'RD400', hint = 'visibility_invalid';
    end if;
    return query select c.key, (c.value #>> '{}')::boolean from jsonb_each(p_changes) c;
end $$;

-- trips.noise_visibility_write: set or clear one layer's value for one kind, and say whether the row changed.
-- Callers: procedures only (the three setters). Not granted. The caller has set app.bypass_rls and checked rights.
-- Parameters: p_scope ('platform', 'fleet' or 'owner'), p_tenant (null only for platform), p_kind, p_visible (null
-- removes the row, so the layer below decides again), p_actor.
create or replace function trips.noise_visibility_write(p_scope text, p_tenant uuid, p_kind text, p_visible boolean,
                                                        p_actor uuid)
returns integer
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_rows integer;
begin
    if p_visible is null then
        delete from trips.noise_visibility v
        where v.scope = p_scope and v.kind = p_kind and v.tenant_id is not distinct from p_tenant;
    elsif p_scope = 'platform' then
        insert into trips.noise_visibility as v(scope, tenant_id, kind, visible, updated_by)
        values ('platform', null, p_kind, p_visible, p_actor)
        on conflict (kind) where scope = 'platform' do update
            set visible = excluded.visible, updated_at = now(), updated_by = excluded.updated_by
            where v.visible is distinct from excluded.visible;
    else
        insert into trips.noise_visibility as v(scope, tenant_id, kind, visible, updated_by)
        values (p_scope, p_tenant, p_kind, p_visible, p_actor)
        on conflict (scope, tenant_id, kind) where tenant_id is not null do update
            set visible = excluded.visible, updated_at = now(), updated_by = excluded.updated_by
            where v.visible is distinct from excluded.visible;
    end if;
    get diagnostics v_rows = row_count;
    return v_rows;
end $$;

-- trips.noise_visibility_get: what an owner's screens show, one row per kind.
-- Callers: rada_api (member with fleet_view).
-- Parameters: p_actor, p_tenant.
-- Returns all five kinds, always, in the order loop, garage, car_wash, fuel, positioning: shown, and the layer that
-- decided it ('owner', 'fleet', 'platform' or 'seed').
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: read-only. A vehicle-scoped member reads the same rows: this is a fleet-wide display setting, not a
-- vehicle's data.
create or replace function trips.noise_visibility_get(p_actor uuid, p_tenant uuid)
returns table(kind text, shown boolean, source text)
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    perform set_config('app.bypass_rls', 'on', true);
    return query select s.kind, s.shown, s.source from trips.noise_shown(p_tenant) s;
end $$;

-- trips.noise_visibility_set: the owner's own override for their fleet.
-- Callers: rada_api (member with zones_edit, unscoped).
-- Parameters: p_actor, p_tenant, p_changes (kind -> true or false, or null to clear the override and let the
-- per-fleet or platform value decide again).
-- Returns how many rows this call wrote or cleared; setting a kind to what it already was writes nothing.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied; RD400
-- visibility_invalid.
-- Invariants:
--  1. A member with a vehicle_scope is refused: this setting is the whole fleet's, so a member who may see only
--     some plates may not change it.
--  2. The owner's layer only. A staff's platform default and per-fleet value are untouched, so clearing an override
--     returns the fleet to what the staff set.
--  3. Audited with the changes as given. Display only: no trip, pay or report total is affected.
create or replace function trips.noise_visibility_set(p_actor uuid, p_tenant uuid, p_changes jsonb)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
    v_c record;
    v_rows integer := 0;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    if v_m.vehicle_scope is not null then
        raise exception 'this setting belongs to the whole fleet'
            using errcode = 'RD403', hint = 'permission_denied';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    for v_c in select c.kind, c.visible from trips.noise_visibility_changes(p_changes, true) c loop
        v_rows := v_rows + trips.noise_visibility_write('owner', p_tenant, v_c.kind, v_c.visible, p_actor);
    end loop;
    if v_rows > 0 then
        perform audit.record(p_actor, p_tenant, 'trips.noise_visibility_set',
                             jsonb_build_object('scope', 'owner', 'changes', p_changes, 'rows', v_rows));
    end if;
    return v_rows;
end $$;

-- trips.noise_visibility_detail: the office panel's read, the three layers side by side.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_tenant (null returns the platform layer alone, with no fleet and no owner value).
-- Returns one row per kind: the platform default, the fleet's value, the owner's override (null where that layer
-- says nothing) and what is in force.
-- Raises: RD403 from identity.assert_staff; RD404 tenant_not_found.
-- Invariants: read-only, and it shows what the owner has set, so a staff can see what they would be overriding.
create or replace function trips.noise_visibility_detail(p_actor uuid, p_tenant uuid default null)
returns table(kind text, platform_shown boolean, fleet_shown boolean, owner_shown boolean, shown boolean)
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    perform set_config('app.bypass_rls', 'on', true);
    if p_tenant is not null and not exists (select 1 from tenancy.tenants t where t.id = p_tenant) then
        raise exception 'no such tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    return query
        select kk.kind, pv.visible, fv.visible, ov.visible, s.shown
        from trips.noise_kinds() kk
        join trips.noise_shown(p_tenant) s on s.kind = kk.kind
        left join trips.noise_visibility pv on pv.scope = 'platform' and pv.kind = kk.kind
        left join trips.noise_visibility fv
            on p_tenant is not null and fv.scope = 'fleet' and fv.tenant_id = p_tenant and fv.kind = kk.kind
        left join trips.noise_visibility ov
            on p_tenant is not null and ov.scope = 'owner' and ov.tenant_id = p_tenant and ov.kind = kk.kind
        order by kk.ord;
end $$;

-- trips.noise_visibility_platform_set: the platform default per kind, for every fleet that has no value of its own.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_changes (kind -> true or false; null is refused, because a platform default always has a
-- value).
-- Returns how many rows this call wrote; setting a kind to what it already was writes nothing.
-- Raises: RD403 from identity.assert_staff; RD400 visibility_invalid.
-- Invariants: the platform layer only, audited with the changes as given.
create or replace function trips.noise_visibility_platform_set(p_actor uuid, p_changes jsonb)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_c record;
    v_rows integer := 0;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    perform set_config('app.bypass_rls', 'on', true);
    for v_c in select c.kind, c.visible from trips.noise_visibility_changes(p_changes, false) c loop
        v_rows := v_rows + trips.noise_visibility_write('platform', null, v_c.kind, v_c.visible, p_actor);
    end loop;
    if v_rows > 0 then
        perform audit.record(p_actor, null, 'trips.noise_visibility_set',
                             jsonb_build_object('scope', 'platform', 'changes', p_changes, 'rows', v_rows));
    end if;
    return v_rows;
end $$;

-- trips.noise_visibility_fleet_set: the value a staff sets for one fleet, above the platform default and below the
-- owner's own override.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_tenant, p_changes (kind -> true or false, or null to clear the per-fleet value).
-- Returns how many rows this call wrote or cleared.
-- Raises: RD403 from identity.assert_staff; RD404 tenant_not_found; RD400 visibility_invalid.
-- Invariants: the fleet layer only; an owner's override still wins, because the owner's choice decides their own
-- fleet. Audited with the changes as given.
create or replace function trips.noise_visibility_fleet_set(p_actor uuid, p_tenant uuid, p_changes jsonb)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_c record;
    v_rows integer := 0;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    perform set_config('app.bypass_rls', 'on', true);
    if p_tenant is null or not exists (select 1 from tenancy.tenants t where t.id = p_tenant) then
        raise exception 'no such tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    for v_c in select c.kind, c.visible from trips.noise_visibility_changes(p_changes, true) c loop
        v_rows := v_rows + trips.noise_visibility_write('fleet', p_tenant, v_c.kind, v_c.visible, p_actor);
    end loop;
    if v_rows > 0 then
        perform audit.record(p_actor, p_tenant, 'trips.noise_visibility_set',
                             jsonb_build_object('scope', 'fleet', 'changes', p_changes, 'rows', v_rows));
    end if;
    return v_rows;
end $$;

-- trips.noise_runs_for_day: one vehicle's noise runs of the kinds that are shown, inside an operating day.
-- Callers: rada_api (member with fleet_view).
-- Parameters: p_actor, p_tenant, p_vehicle, p_day (an operating day, 03:00 to 03:00 Nairobi).
-- Returns each run newest first: its kind, the zone it left, when it left and came back (null when it never did),
-- the distance in metres and how many loops it made.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied; RD404
-- vehicle_not_found.
-- Invariants:
--  1. A kind that is hidden for this fleet yields no rows, and a fleet with every kind hidden (the seed) reads
--     nothing at all. Visibility is display only: the runs are recorded whatever it says.
--  2. A run belongs to the day it left in, so a loop at 02:00 belongs to the night it came from, like a trip.
--  3. A member with a vehicle_scope outside this plate gets vehicle_not_found, as everywhere else in fleet.
create or replace function trips.noise_runs_for_day(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_day date)
returns table(kind text, zone text, exited_at timestamptz, returned_at timestamptz, distance_m integer,
              loops integer)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_from timestamptz;
    v_until timestamptz;
begin
    perform fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'fleet_view');
    -- The platform layer belongs to no tenant, so the resolution needs to read past the tenant policy; the vehicle
    -- is already the actor's, and both reads below name the tenant and the vehicle.
    perform set_config('app.bypass_rls', 'on', true);
    if p_day is null then
        raise exception 'a day is required' using errcode = 'RD400', hint = 'day_invalid';
    end if;
    select b.start_at, b.end_at into v_from, v_until from core.operating_day_bounds(p_day) b;
    return query
        select e.kind, e.zone, e.exited_at, e.returned_at, e.distance_m, e.loops
        from trips.excursions e
        join trips.noise_shown(p_tenant) s on s.kind = e.kind and s.shown
        where e.vehicle_id = p_vehicle and e.tenant_id = p_tenant
          and e.exited_at >= v_from and e.exited_at < v_until
        order by e.exited_at desc
        limit 500;
end $$;
