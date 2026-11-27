-- fleet.vehicle_statuses: the owner app's fleet list. fleet.latest_positions' rows, each with the time the vehicle
-- entered its current state and the name of the place it is at.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view, a support grant included), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: the rows, their order and the scope are latest_positions' own, so the list and the map never disagree.
-- since is null when there is no fix or the fix is quarantined; for a stale fix it is the time of that fix (offline
-- since); otherwise it is the first fix after the newest fix in the opposite moving state, looking back at most
-- 24 hours and never before the device was linked to the vehicle, and the oldest fix of that window when every fix
-- in it shares the state. A fix moves by the movement input (IO 240) when the device sends one, else at 5 km/h,
-- latest_positions' rule. place_name is the zone the vehicle sits in, else the name of a learned place that is not
-- dismissed and whose grid cell holds the point (most visited first), else null; a quarantined fix has none, so a
-- client never names a place it may not draw.
-- The three time lookups each walk telemetry.positions backwards or forwards from one end of the window and stop at
-- the first row, on positions_dedupe's (imei, time) prefix, rather than reading the window into a CTE: a fleet whose
-- trackers report every few seconds has tens of thousands of fixes a day, and reading them all took the owner app's
-- list past the API's five-second pool deadline, which the app showed as Rada being unavailable.
create or replace function fleet.vehicle_statuses(p_actor uuid, p_tenant uuid)
returns table(vehicle_id uuid, plate text, imei text, "time" timestamptz, received_at timestamptz,
              lat double precision, lon double precision, angle integer, speed integer, ignition integer,
              online boolean, stale boolean, quarantined boolean, moving boolean, zone_name text,
              since timestamptz, place_name text)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
#variable_conflict use_column
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    return query
        with p as (
            select l.*,
                   greatest(l.time - interval '24 hours', d.effective_from) as window_from,
                   l.time is not null and not l.quarantined and not l.stale as dated
            from fleet.latest_positions(p_actor, p_tenant) with ordinality l
            left join fleet.vehicle_devices d on d.vehicle_id = l.vehicle_id and d.effective_to is null
        )
        select p.vehicle_id, p.plate, p.imei, p.time, p.received_at, p.lat, p.lon, p.angle, p.speed, p.ignition,
               p.online, p.stale, p.quarantined, p.moving, p.zone_name,
               case when p.time is null or p.quarantined then null
                    when p.stale then p.time
                    else coalesce(entered.time, oldest.time, p.time)
               end,
               case when p.quarantined then null else coalesce(p.zone_name, place.name) end
        from p
        left join lateral (
            select x.time
            from telemetry.positions x
            where p.dated and x.imei = p.imei and x.time >= p.window_from and x.time <= p.time
              and not x.quarantined
              and (case when x.io ? '240' then (x.io ->> '240') = '1'
                        else coalesce(x.speed, 0) >= 5 end) is distinct from p.moving
            order by x.time desc
            limit 1
        ) flipped on true
        left join lateral (
            select x.time
            from telemetry.positions x
            where x.imei = p.imei and x.time > flipped.time and x.time <= p.time and not x.quarantined
            order by x.time
            limit 1
        ) entered on true
        left join lateral (
            select x.time
            from telemetry.positions x
            where p.dated and flipped.time is null
              and x.imei = p.imei and x.time >= p.window_from and x.time <= p.time and not x.quarantined
            order by x.time
            limit 1
        ) oldest on true
        left join lateral (
            select lp.name
            from fleet.learned_places lp
            where not p.quarantined and p.zone_name is null and p.lat is not null
              and lp.tenant_id = p_tenant and lp.name is not null and lp.status <> 'dismissed'
              and lp.cell_lat = floor(round(p.lat * 1000000) / lp.cell_size)
              and lp.cell_lon = floor(round(p.lon * 1000000) / lp.cell_size)
            order by lp.visits desc, lp.id
            limit 1
        ) place on true
        order by p.ordinality;
end $$;
