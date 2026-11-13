-- trips.route_norm_trips: a tenant's closed trips on a known route over a span, for the worker's route norms.
-- Callers: rada_worker.
-- Parameters: p_tenant; p_from, p_to (started_at in [p_from, p_to), at most 92 days); p_after_started, p_after_id
-- (the keyset, the last row of the page before; both null from the start); p_limit 1..1000.
-- Returns each trip of engine version 2 or 3 that is not live and has a route key, by (started_at, id): its route
-- key, times, status, how it closed, whether it was closed stale, its GPS distance and its odometer at departure and
-- arrival. Which of these count towards a norm is the worker's rule (norms.py), so nothing else is filtered here.
-- Raises: RD400 range_invalid, limit_invalid.
create or replace function trips.route_norm_trips(p_tenant uuid, p_from timestamptz, p_to timestamptz,
                                                  p_after_started timestamptz default null,
                                                  p_after_id uuid default null, p_limit integer default 500)
returns table(id uuid, route_key text, started_at timestamptz, ended_at timestamptz, status text, close_reason text,
              stale_close boolean, distance_m integer, departure_odometer_m bigint, arrival_odometer_m bigint)
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
begin
    if p_from is null or p_to is null or p_from >= p_to or p_to - p_from > interval '92 days'
       or (p_after_started is null) <> (p_after_id is null) then
        raise exception 'the span is 1 microsecond to 92 days, and the keyset is both or neither'
            using errcode = 'RD400', hint = 'range_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'the limit is 1..1000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select t.id, t.route_key, t.started_at, t.ended_at, t.status, t.close_reason, t.stale_close, t.distance_m,
               t.departure_odometer_m, t.arrival_odometer_m
        from trips.trips t
        where t.tenant_id = p_tenant and t.started_at >= p_from and t.started_at < p_to
          and (p_after_started is null or (t.started_at, t.id) > (p_after_started, p_after_id))
          and t.engine_version in (2, 3) and t.status <> 'live' and t.route_key is not null
        order by t.started_at, t.id
        limit p_limit;
end $$;

-- trips.route_norms_apply: replace a tenant's route norms with the worker's latest.
-- Callers: rada_worker (the learning job, after it has worked out every band of every route).
-- Parameters: p_tenant; p_rows, an array of at most 5000 objects with exactly the keys route_key (^[a-z0-9-]{1,60}$),
-- band (the band's start hour, 0..23), trips (1 or more), duration_p25_s, duration_p50_s, duration_p75_s (whole
-- seconds 0..604800, ascending), distance_p25_m, distance_p50_m, distance_p75_m (whole metres 0..2000000, ascending)
-- and distance_source (odometer or gps). An empty array clears the tenant's norms.
-- Returns: the rows written.
-- Raises: RD400 norms_invalid (not an array, too many, an object of the wrong shape, a value out of range or out of
-- order, two rows for one route and band, or a tenant that does not exist).
-- Invariants: the tenant's rows are deleted and the new ones inserted in one transaction, so a reader sees the old
-- set or the new one, never a mix; every row gets computed_at = now(). Any band with one trip or more is accepted, but
-- the worker sends only bands with at least norm_min_trips trips, and the API read hides any below it, so raising
-- that threshold takes effect at once while lowering it waits for the next learning pass. The table's checks
-- (migration 0063) hold the same rules; they are raised here as norms_invalid so the worker gets a hint.
create or replace function trips.route_norms_apply(p_tenant uuid, p_rows jsonb)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_keys constant text[] := array['route_key', 'band', 'trips', 'duration_p25_s', 'duration_p50_s',
                                    'duration_p75_s', 'distance_p25_m', 'distance_p50_m', 'distance_p75_m',
                                    'distance_source'];
    v_written integer;
begin
    if p_tenant is null or jsonb_typeof(p_rows) is distinct from 'array' or jsonb_array_length(p_rows) > 5000
       or exists (select 1 from jsonb_array_elements(p_rows) x
                  where jsonb_typeof(x) <> 'object'
                     or not (x ?& v_keys)
                     or exists (select 1 from jsonb_object_keys(x) k where k <> all (v_keys))
                     or jsonb_typeof(x -> 'route_key') <> 'string'
                     or jsonb_typeof(x -> 'distance_source') <> 'string'
                     or exists (select 1 from unnest(v_keys[2:9]) n where jsonb_typeof(x -> n) <> 'number')) then
        raise exception 'rows is an array of at most 5000 objects with exactly a route key, a band, a trip count, '
                        'three duration and three distance percentiles, and a distance source'
            using errcode = 'RD400', hint = 'norms_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    delete from trips.route_norms where tenant_id = p_tenant;
    begin
        insert into trips.route_norms(tenant_id, route_key, band, trips, duration_p25_s, duration_p50_s,
                                      duration_p75_s, distance_p25_m, distance_p50_m, distance_p75_m,
                                      distance_source, computed_at)
        select p_tenant, x ->> 'route_key', (x ->> 'band')::smallint, (x ->> 'trips')::integer,
               (x ->> 'duration_p25_s')::integer, (x ->> 'duration_p50_s')::integer,
               (x ->> 'duration_p75_s')::integer, (x ->> 'distance_p25_m')::integer,
               (x ->> 'distance_p50_m')::integer, (x ->> 'distance_p75_m')::integer, x ->> 'distance_source', now()
        from jsonb_array_elements(p_rows) x;
    exception when invalid_text_representation or numeric_value_out_of_range or check_violation
                   or unique_violation or foreign_key_violation then
        raise exception 'each norm has a route key, a band start hour 0..23, at least one trip, whole percentiles '
                        'in range and in order, a source of odometer or gps, and one row per route and band, for a '
                        'tenant that exists'
            using errcode = 'RD400', hint = 'norms_invalid';
    end;
    get diagnostics v_written = row_count;
    return v_written;
end $$;

-- trips.route_norms_for: a fleet's usual trip per route and time-of-day band, for the owner's trip screens.
-- Callers: rada_api.
-- Parameters: p_actor; p_tenant; p_route_key, one route (^[a-z0-9-]{1,60}$), or null for every route.
-- Returns one row per route and band with at least norm_min_trips trips under the active thresholds, ordered by
-- route_key and band_start_hour: the band's start hour, its end hour (the next start hour in the active
-- norm_band_hours, wrapping past midnight to the first; equal to the start when there is one band), the trip count,
-- the 25th, 50th and 75th percentile duration and distance, where the distances came from, and when the worker
-- worked them out. No rows means no usual trip yet, and the screen hides the line.
-- Raises: RD403 from tenancy.assert_member (actor_unknown, actor_disabled, not_a_member, tenant_inactive,
-- permission_denied); RD400 route_key_invalid.
-- Invariants:
--  1. A member with a vehicle_scope reads no rows: a norm is built from every vehicle's trips, and a band one vehicle
--     drove alone is that vehicle's times, so a member who may see only some plates gets no usual trip.
--  2. A stored band that is no longer a start hour in the active norm_band_hours (the hours changed and the worker
--     has not run since) ends at the next active start after it.
create or replace function trips.route_norms_for(p_actor uuid, p_tenant uuid, p_route_key text default null)
returns table(route_key text, band_start_hour smallint, band_end_hour smallint, trips integer,
              duration_p25_s integer, duration_p50_s integer, duration_p75_s integer, distance_p25_m integer,
              distance_p50_m integer, distance_p75_m integer, distance_source text, computed_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
    v_active trips.engine_thresholds;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    if p_route_key is not null and p_route_key !~ '^[a-z0-9-]{1,60}$' then
        raise exception 'a route key is 1 to 60 lowercase letters, digits and hyphens'
            using errcode = 'RD400', hint = 'route_key_invalid';
    end if;
    if v_m.vehicle_scope is not null then
        return;
    end if;
    v_active := trips.thresholds_active();
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select n.route_key, n.band,
               coalesce((select min(h) from unnest(v_active.norm_band_hours) h where h > n.band),
                        v_active.norm_band_hours[1]),
               n.trips, n.duration_p25_s, n.duration_p50_s, n.duration_p75_s, n.distance_p25_m, n.distance_p50_m,
               n.distance_p75_m, n.distance_source, n.computed_at
        from trips.route_norms n
        where n.tenant_id = p_tenant and (p_route_key is null or n.route_key = p_route_key)
          and n.trips >= v_active.norm_min_trips
        order by n.route_key, n.band;
end $$;
