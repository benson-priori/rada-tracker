-- trips.trip_track: the GPS fixes of one trip the actor may see, oldest first, for the owner app to draw its track.
-- Callers: rada_api (GET /trips/{trip_id}/track), which drops bad fixes and simplifies the line for display.
-- Parameters: p_actor, p_tenant, p_trip; p_limit (2 to 5000, default 5000) caps the rows returned.
-- Raises: as trips.visible_trip: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive,
-- permission_denied; RD404 trip_not_found.
-- Invariants: the fixes are those of every device linked to the trip's vehicle while it was linked, from the trip's
-- start to its end (to now for a live trip), never a quarantined one. Past p_limit they are thinned evenly, keeping
-- the first and the last, so a long trip still draws end to end. A trip with no fixes returns no rows.
-- How many fixes the window holds is counted by a subquery over that same window, evaluated once, rather than by
-- count(*) over (), which held every fix of the window in memory with its IO payload to answer one number: a live
-- trip open for a day is tens of thousands of fixes, and a window that large spilled to disk on a database with
-- 4 MB of work_mem, which is where the seconds went.
create or replace function trips.trip_track(p_actor uuid, p_tenant uuid, p_trip uuid, p_limit integer default 5000)
returns setof telemetry.position_t
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_limit integer := greatest(2, least(coalesce(p_limit, 5000), 5000));
    v_vehicle uuid;
    v_from timestamptz;
    v_until timestamptz;
begin
    perform trips.visible_trip(p_actor, p_tenant, p_trip);
    select t.vehicle_id, t.started_at, coalesce(t.ended_at, now()) into v_vehicle, v_from, v_until
    from trips.trips t
    where t.id = p_trip and t.tenant_id = p_tenant;
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select f.seq, f.imei, f.time, f.received_at, f.lat, f.lon, f.alt, f.angle, f.sats, f.speed, f.priority,
               f.event_io, f.io, f.quarantined
        from (
            select p.seq, p.imei, p.time, p.received_at, p.lat, p.lon, p.alt, p.angle, p.sats, p.speed, p.priority,
                   p.event_io, p.io, p.quarantined,
                   row_number() over (order by p.time, p.seq) as n,
                   (select count(*)
                    from fleet.vehicle_devices c
                    join telemetry.positions q on q.imei = c.imei and q.time >= c.effective_from
                                              and q.time < coalesce(c.effective_to, 'infinity'::timestamptz)
                    where c.vehicle_id = v_vehicle and q.time >= v_from and q.time <= v_until
                      and not q.quarantined) as total
            from fleet.vehicle_devices d
            join telemetry.positions p on p.imei = d.imei and p.time >= d.effective_from
                                      and p.time < coalesce(d.effective_to, 'infinity'::timestamptz)
            where d.vehicle_id = v_vehicle and p.time >= v_from and p.time <= v_until and not p.quarantined
        ) f
        where f.total <= v_limit
           or f.n = f.total
           or (f.n - 1) % ceil(f.total::numeric / (v_limit - 1))::bigint = 0
        order by f.n;
end $$;
