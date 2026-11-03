-- trips.list_for_day: the trips of one operating day, for the owner's day screen.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_day (an operating day, 03:00 to 03:00 Nairobi),
-- p_vehicle (null means every vehicle in scope), p_before (a trip id, the last row of the previous page; null for
-- the first page), p_limit (1..500; null for the whole day).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied; RD400
-- limit_invalid.
-- Invariants: a member with a vehicle_scope sees only their plates, and a vehicle outside the scope yields no
-- rows rather than an error, because this is a list and a 404 would tell them the vehicle exists. The day is
-- the operating day stored on the trip, so a 02:00 trip belongs to the night it came from. Newest first by
-- started_at, then id. A p_before that is not among the trips this call would list (another day, another vehicle
-- filter, out of scope, another tenant's or unknown) gives no rows, so a cursor cannot probe. expected_cents and
-- taken_cents are null unless payments.sees_money (Q11), as in the reports; every other column is unchanged.
drop function if exists trips.list_for_day(uuid, uuid, date, uuid);
create or replace function trips.list_for_day(p_actor uuid, p_tenant uuid, p_day date, p_vehicle uuid default null,
                                              p_before uuid default null, p_limit integer default null)
returns setof trips.trip_t
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
    v_money boolean;
    v_t trips.trip_t;
    v_before_at timestamptz;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    if p_limit is not null and p_limit not between 1 and 500 then
        raise exception 'limit is 1 to 500' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    if p_before is not null then
        select t.started_at into v_before_at
        from trips.trips t
        join fleet.vehicles v on v.id = t.vehicle_id
        where t.id = p_before and t.tenant_id = p_tenant and t.operating_day = p_day
          and (p_vehicle is null or t.vehicle_id = p_vehicle)
          and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope));
        if v_before_at is null then
            return;
        end if;
    end if;
    v_money := payments.sees_money(v_m);
    for v_t in
        select r.*
        from trips.trips t
        join fleet.vehicles v on v.id = t.vehicle_id
        cross join lateral trips.trip_row(t.id) r
        where t.tenant_id = p_tenant and t.operating_day = p_day
          and (p_vehicle is null or t.vehicle_id = p_vehicle)
          and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
          and (p_before is null or (t.started_at, t.id) < (v_before_at, p_before))
        order by t.started_at desc, t.id desc
        limit p_limit
    loop
        if not v_money then
            v_t.expected_cents := null;
            v_t.taken_cents := null;
        end if;
        return next v_t;
    end loop;
end $$;

-- trips.trip_get: one trip.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_trip.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 trip_not_found.
-- Invariants: an unknown trip, one of another tenant and one on a vehicle outside the actor's scope are the
-- same answer (trips.visible_trip), so a trip id cannot be probed. The money columns are gated as in
-- trips.list_for_day.
create or replace function trips.trip_get(p_actor uuid, p_tenant uuid, p_trip uuid)
returns trips.trip_t
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
    v_t trips.trip_t;
begin
    v_m := trips.visible_trip(p_actor, p_tenant, p_trip);
    v_t := trips.trip_row(p_trip);
    if not payments.sees_money(v_m) then
        v_t.expected_cents := null;
        v_t.taken_cents := null;
    end if;
    return v_t;
end $$;

-- trips.trip_checkpoints_get: the route checkpoints one trip was judged against, for its map.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_trip.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 trip_not_found.
-- Invariants: the access and the answers of trips.trip_get (trips.visible_trip), so a trip id cannot be probed.
-- Rows by idx, the route's order; none for a trip that was not judged against a learned route. The rows are the
-- snapshot the engine wrote at the close, so a later publish, zone delete or set prune never moves them. Kept off
-- trip_t, so the day list stays light.
create or replace function trips.trip_checkpoints_get(p_actor uuid, p_tenant uuid, p_trip uuid)
returns table(idx smallint, lat double precision, lon double precision, passed_at timestamptz, counted boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
begin
    perform trips.visible_trip(p_actor, p_tenant, p_trip);
    return query
        select c.idx, c.lat, c.lon, c.passed_at, c.counted
        from trips.trip_checkpoints c
        where c.trip_id = p_trip and c.tenant_id = p_tenant
        order by c.idx;
end $$;

-- trips.live_for_tenant: the trips happening now, for the "on a trip" tile.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: at most one live trip per vehicle, which a partial unique index guarantees; scope applies. The money
-- columns are gated as in trips.list_for_day.
create or replace function trips.live_for_tenant(p_actor uuid, p_tenant uuid)
returns setof trips.trip_t
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
    v_money boolean;
    v_t trips.trip_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    v_money := payments.sees_money(v_m);
    for v_t in
        select r.*
        from trips.trips t
        join fleet.vehicles v on v.id = t.vehicle_id
        cross join lateral trips.trip_row(t.id) r
        where t.tenant_id = p_tenant and t.status = 'live'
          and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
        order by t.started_at
    loop
        if not v_money then
            v_t.expected_cents := null;
            v_t.taken_cents := null;
        end if;
        return next v_t;
    end loop;
end $$;

-- trips.expected_for_route: what a trip on this route usually takes at this time of day.
-- Callers: rada_api.
-- Parameters: p_actor (member with payments_view), p_tenant, p_route_key, p_at (defaults to now()).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, feature_off.
-- Invariants: zero rows when the cell has not reached the minimum sample, so a screen can stay quiet rather
-- than quote a median of two. The band is three hours of the operating day, which starts at 03:00 Nairobi. A
-- median is money, so a package without payments is refused, as the payments reads are.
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
    perform billing.require_feature(p_tenant, 'payments');
    v_band := trips.hour_band(coalesce(p_at, now()));
    return query
        select e.median_cents, e.n, e.hour_band::integer
        from trips.expected_takings e
        where e.tenant_id = p_tenant and e.route_key = p_route_key and e.hour_band = v_band;
end $$;
