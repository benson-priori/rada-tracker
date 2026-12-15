-- alerts.job_idle_at_terminus: raise idle_at_terminus for a vehicle that has stood at a terminus longer than the
-- usual wait there, and resolve the ones whose vehicle has moved on.
-- Callers: rada_worker, every few minutes (repeated while a call returns considered = p_limit).
-- Parameters: p_limit (1..1000 alerts per call). Every threshold is read from alerts.settings (alerts.rules_set),
-- never passed, so a staff change applies on the next run.
-- Returns raised (new alerts), considered (waits over their threshold on this call's page) and resolved.
-- Raises: RD400 limit_invalid.
-- Invariants:
--  1. A wait: the vehicle is active, its newest trip is closed (done or short) and ended in a main zone, one
--     trips start and end at however it was made (learned, drawn by hand or named from the phone), that is not an
--     overnight place, a garage, a car wash or a petrol station (the zone of that name in the published set the trip
--     was built with, else the newest), its linked tracker has
--     reported since the trip ended, from inside that zone, and was heard within the tracker_silent window (a silent
--     tracker is tracker_silent's alert, not this one). The device is the tenant's, neither quarantined nor retired,
--     and the tenant is active with the alerts feature.
--  2. The usual wait at a terminus is learned from the fleet's own trips: for each closed trip that ended there over
--     the last idle_lookback_days operating days, the time until the same vehicle's next trip, when that trip left
--     from the same zone on the same operating day. Trips saved under one of the zone's other names count, so a
--     renamed terminus keeps its usual wait. The median of those waits is the usual wait; with fewer than
--     idle_min_samples of them the terminus has no usual wait and nothing is raised there, never a guess.
--  3. A wait is raised once it lasts longer than idle_factor_pct percent of the usual wait and at least
--     idle_min_minutes, only while Nairobi time is between idle_day_start and idle_day_end, and only for a trip that
--     ended after today's idle_day_start, so a vehicle parked overnight at its terminus raises nothing in the morning.
--  4. One alert per wait: the key is 'idle_at_terminus:<trip id>', so a second or overlapping run adds nothing new.
--     Waits already raised are left out before the page is cut, so a full page always holds new ones. Pages go
--     longest wait first.
--  5. The title is '<plate> idle at <zone>' and the body 'No trip since HH:MM.' (Nairobi), never a phone number; a
--     zone name that would put one in the title is skipped. The payload carries place, since (the trip's end), the
--     zone's centre and radius, the usual and current wait in minutes and the sample count. The alert carries the
--     vehicle and the trip.
--  6. An open or acknowledged idle_at_terminus alert is resolved, with no actor, once its vehicle has started a trip
--     after it, or has reported from outside the zone since; its queued notices then fail alert_resolved at the
--     claim. At most 1000 per call; the rest wait for the next run.
--  7. A machine path with no actor and no audit record: its inputs are the trips and the tracker's reports.
create or replace function alerts.job_idle_at_terminus(p_limit integer default 200)
returns table(raised integer, considered integer, resolved integer)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_r alerts.settings;
    v_c record;
    v_local timestamp := now() at time zone 'Africa/Nairobi';
    v_day_from timestamptz;
    v_title text;
begin
    if p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'the limit is 1..1000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select * into v_r from alerts.settings s where s.id;
    raised := 0;
    considered := 0;

    with gone as (
        select a.id,
               case when exists (select 1 from trips.trips t
                                 where t.vehicle_id = a.vehicle_id
                                   and t.started_at > (a.payload ->> 'since')::timestamptz)
                    then 'trip_started' else 'left_terminus' end as note
        from alerts.alerts a
        where a.kind = 'idle_at_terminus' and a.status <> 'resolved'
          and (exists (select 1 from trips.trips t
                       where t.vehicle_id = a.vehicle_id and t.started_at > (a.payload ->> 'since')::timestamptz)
               or exists (select 1 from fleet.vehicle_devices vd
                          join telemetry.latest l on l.imei = vd.imei
                          where vd.vehicle_id = a.vehicle_id and vd.effective_to is null
                            and l.time > a.raised_at
                            and alerts.distance_m(l.lat, l.lon, (a.payload ->> 'lat')::double precision,
                                                  (a.payload ->> 'lon')::double precision)
                                > (a.payload ->> 'radius_m')::double precision))
        order by a.raised_at
        limit 1000
    )
    update alerts.alerts a set status = 'resolved', resolved_at = now(), resolution_note = g.note
    from gone g where a.id = g.id;
    get diagnostics resolved = row_count;

    if v_local::time not between v_r.idle_day_start and v_r.idle_day_end then
        return next;
        return;
    end if;
    v_day_from := (v_local::date + v_r.idle_day_start) at time zone 'Africa/Nairobi';

    for v_c in
        with candidate as materialized (
            select v.id as vehicle_id, v.tenant_id, v.plate, t.id as trip_id, t.end_zone, t.ended_at,
                   z.names, z.lat, z.lon, z.radius_m
            from fleet.vehicles v
            join fleet.vehicle_devices vd on vd.vehicle_id = v.id and vd.effective_to is null
            join devices.devices d on d.imei = vd.imei
            join telemetry.latest l on l.imei = vd.imei
            cross join lateral (select t.id, t.status, t.end_zone, t.ended_at, t.zone_set_version
                                from trips.trips t where t.vehicle_id = v.id
                                order by t.started_at desc limit 1) t
            cross join lateral (select z.name || z.aliases as names, z.lat, z.lon, z.radius_m
                                from fleet.zones z
                                where z.zone_set_id = (select s.id from fleet.zone_sets s
                                                       where s.tenant_id = v.tenant_id and s.status = 'published'
                                                         and (t.zone_set_version is null
                                                              or s.version <= t.zone_set_version)
                                                       order by s.version desc limit 1)
                                  and z.name = t.end_zone and z.main and z.kind in ('terminus', 'stage')
                                order by z.radius_m, z.id limit 1) z
            where v.status = 'active'
              and d.tenant_id = v.tenant_id and not d.quarantined and d.status <> 'retired'
              and d.last_seen >= now() - make_interval(mins => v_r.tracker_silent_minutes)
              and t.status in ('done', 'short') and t.ended_at is not null
              and t.ended_at >= v_day_from
              and t.ended_at <= now() - make_interval(mins => v_r.idle_min_minutes)
              and l.time > t.ended_at
              and alerts.distance_m(l.lat, l.lon, z.lat, z.lon) <= z.radius_m
              and not exists (select 1 from alerts.alerts a
                              where a.tenant_id = v.tenant_id and a.dedupe_key = 'idle_at_terminus:' || t.id::text)
        ), gated as materialized (
            select tn.id from tenancy.tenants tn
            where tn.id in (select c.tenant_id from candidate c) and tn.status = 'active'
              and coalesce(billing.feature_enabled(tn.id, 'alerts'), false)
        ), usual as materialized (
            select k.tenant_id, k.names, count(*)::integer as samples,
                   percentile_cont(0.5) within group (order by extract(epoch from n.started_at - p.ended_at))
                       as usual_s
            from (select distinct c.tenant_id, c.names from candidate c join gated g on g.id = c.tenant_id) k
            join trips.trips p on p.tenant_id = k.tenant_id and p.end_zone = any(k.names)
                              and p.operating_day >= core.operating_day(now()) - v_r.idle_lookback_days
                              and p.status in ('done', 'short') and p.ended_at is not null
            cross join lateral (select n.started_at, n.start_zone, n.operating_day
                                from trips.trips n
                                where n.vehicle_id = p.vehicle_id and n.started_at >= p.ended_at
                                order by n.started_at limit 1) n
            where n.operating_day = p.operating_day and n.start_zone = any(k.names)
            group by k.tenant_id, k.names
        )
        select c.vehicle_id, c.tenant_id, c.plate, c.trip_id, c.end_zone, c.ended_at, c.lat, c.lon, c.radius_m,
               u.samples, round(u.usual_s / 60)::integer as usual_minutes,
               floor(extract(epoch from now() - c.ended_at) / 60)::integer as idle_minutes
        from candidate c
        join gated g on g.id = c.tenant_id
        join usual u on u.tenant_id = c.tenant_id and u.names = c.names
        where u.samples >= v_r.idle_min_samples
          and extract(epoch from now() - c.ended_at)
              > greatest(u.usual_s * v_r.idle_factor_pct / 100.0, v_r.idle_min_minutes * 60)
        order by c.ended_at, c.vehicle_id
        limit p_limit
    loop
        considered := considered + 1;
        v_title := v_c.plate || ' idle at ' || v_c.end_zone;
        continue when length(v_title) > 120 or alerts.phone_shaped(v_title);
        if (select r.is_new from alerts.raise_alert(
                v_c.tenant_id, 'idle_at_terminus', 'warning', 'idle_at_terminus:' || v_c.trip_id::text,
                v_title,
                'No trip since ' || to_char(v_c.ended_at at time zone 'Africa/Nairobi', 'HH24:MI') || '.',
                v_c.vehicle_id, v_c.trip_id,
                jsonb_build_object('place', v_c.end_zone, 'since', v_c.ended_at, 'lat', v_c.lat, 'lon', v_c.lon,
                                   'radius_m', v_c.radius_m, 'usual_minutes', v_c.usual_minutes,
                                   'idle_minutes', v_c.idle_minutes, 'samples', v_c.samples)) r) then
            raised := raised + 1;
        end if;
    end loop;
    return next;
end $$;
