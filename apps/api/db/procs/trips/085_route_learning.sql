-- trips.route_learning_trips: a tenant's trips that reached another terminus over a span, for the worker's route
-- learning.
-- Callers: rada_worker.
-- Parameters: p_tenant; p_from, p_to (started_at in [p_from, p_to), at most 92 days); p_after_started, p_after_id
-- (the keyset, the last row of the page before; both null from the start); p_limit 1..1000.
-- Returns each trip of engine version 2 or 3 closed as arrived or off_route_end, whatever its validation status, by
-- (started_at, id): its vehicle, times, the zones it ran between by name, and the zone set version it was judged
-- under. Version 3 is included because a tenant switched to it would otherwise stop learning routes and keep
-- publishing the old ones; what reaches learning is still revenue trips to another terminus only, since a noise run
-- is never a trip but a row in trips.excursions. off_route_end is an arrival at a terminus that no route learned from
-- the origin ends at: left out, an origin with one learned route could never learn a second, as every run to the new
-- terminus closes off route. The learning still keeps only the pairs run on three operating days or more.
-- Its positions are trips.rerun_positions(vehicle_id, started_at - 1 microsecond,
-- ended_at + 1 microsecond, ...), paged by time.
-- Raises: RD400 range_invalid, limit_invalid.
create or replace function trips.route_learning_trips(p_tenant uuid, p_from timestamptz, p_to timestamptz,
                                                      p_after_started timestamptz default null,
                                                      p_after_id uuid default null, p_limit integer default 500)
returns table(id uuid, vehicle_id uuid, started_at timestamptz, ended_at timestamptz, start_zone text,
              end_zone text, zone_set_version integer)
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
        select t.id, t.vehicle_id, t.started_at, t.ended_at, t.start_zone, t.end_zone, t.zone_set_version
        from trips.trips t
        where t.tenant_id = p_tenant and t.started_at >= p_from and t.started_at < p_to
          and (p_after_started is null or (t.started_at, t.id) > (p_after_started, p_after_id))
          and t.engine_version in (2, 3) and t.close_reason in ('arrived', 'off_route_end')
        order by t.started_at, t.id
        limit p_limit;
end $$;
