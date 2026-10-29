-- trips.list_for_day: the trips of one operating day, for the owner's day screen.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_day (an operating day, 03:00 to 03:00 Nairobi),
-- p_vehicle (null means every vehicle in scope).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: a member with a vehicle_scope sees only their plates, and a vehicle outside the scope yields no
-- rows rather than an error, because this is a list and a 404 would tell them the vehicle exists. The day is
-- the operating day stored on the trip, so a 02:00 trip belongs to the night it came from.
create or replace function trips.list_for_day(p_actor uuid, p_tenant uuid, p_day date, p_vehicle uuid default null)
returns setof trips.trip_t
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    return query
        select (trips.trip_row(t.id)).*
        from trips.trips t
        join fleet.vehicles v on v.id = t.vehicle_id
        where t.tenant_id = p_tenant and t.operating_day = p_day
          and (p_vehicle is null or t.vehicle_id = p_vehicle)
          and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
        order by t.started_at desc;
end $$;

-- trips.trip_get: one trip.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_trip.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 trip_not_found.
-- Invariants: an unknown trip, one of another tenant and one on a vehicle outside the actor's scope are the
-- same answer, so a trip id cannot be probed.
create or replace function trips.trip_get(p_actor uuid, p_tenant uuid, p_trip uuid)
returns trips.trip_t
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
    v_plate text;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    select v.plate into v_plate
    from trips.trips t join fleet.vehicles v on v.id = t.vehicle_id
    where t.id = p_trip and t.tenant_id = p_tenant;
    if v_plate is null or (v_m.vehicle_scope is not null and not (v_plate = any(v_m.vehicle_scope))) then
        raise exception 'no such trip' using errcode = 'RD404', hint = 'trip_not_found';
    end if;
    return trips.trip_row(p_trip);
end $$;

-- trips.live_for_tenant: the trips happening now, for the "on a trip" tile.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: at most one live trip per vehicle, which a partial unique index guarantees; scope applies.
create or replace function trips.live_for_tenant(p_actor uuid, p_tenant uuid)
returns setof trips.trip_t
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    return query
        select (trips.trip_row(t.id)).*
        from trips.trips t
        join fleet.vehicles v on v.id = t.vehicle_id
        where t.tenant_id = p_tenant and t.status = 'live'
          and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
        order by t.started_at;
end $$;

-- trips.expected_for_route: what a trip on this route usually takes at this time of day.
-- Callers: rada_api.
-- Parameters: p_actor (member with payments_view), p_tenant, p_route_key, p_at (defaults to now()).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: zero rows when the cell has not reached the minimum sample, so a screen can stay quiet rather
-- than quote a median of two. The band is three hours of the operating day, which starts at 03:00 Nairobi.
create or replace function trips.expected_for_route(p_actor uuid, p_tenant uuid, p_route_key text,
                                                    p_at timestamptz default null)
returns table(median_cents integer, n integer, hour_band integer)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_band smallint;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'payments_view');
    v_band := trips.hour_band(coalesce(p_at, now()));
    return query
        select e.median_cents, e.n, e.hour_band::integer
        from trips.expected_takings e
        where e.tenant_id = p_tenant and e.route_key = p_route_key and e.hour_band = v_band;
end $$;
