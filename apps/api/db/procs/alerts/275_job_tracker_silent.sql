-- alerts.job_tracker_silent: raise tracker_silent for a vehicle whose tracker has stopped reporting.
-- Callers: rada_worker, every few minutes (repeated while a call returns considered = p_limit).
-- Parameters: p_silent_for (10 minutes..24 hours without a connection while the engine runs); p_limit (1..1000
-- alerts per call); p_parked_for (p_silent_for..24 hours without a connection while parked). p_parked_for is last
-- with a default, so a call that names only the first two keeps working.
-- Returns raised (new alerts) and considered (silent vehicles on this call's page).
-- Raises: RD400 window_invalid, limit_invalid, parked_invalid.
-- Invariants:
--  1. A vehicle's window is p_silent_for when its latest fix has ignition on (telemetry.latest.ignition = 1), and
--     p_parked_for when it is off or unknown (null), so a parked tracker that reports only at its on-stop period
--     does not alert every night. The window applies to both the silence and the link's age.
--  2. A vehicle is considered when it is active, has a device linked now and for longer than its window, the
--     device is the tenant's, neither quarantined nor retired, and has reported at least once (it has a
--     telemetry.latest row), its devices.devices.last_seen is before now() minus its window, and its tenant is
--     active with the alerts feature (a null answer from billing.feature_enabled counts as off). Silence is read
--     from last_seen, which every ingest and every session start move, not from telemetry.latest.received_at,
--     which a replayed older buffer leaves alone. A device that never sent a record raises nothing.
--  3. One alert per silence: the key is 'tracker_silent:<vehicle>:<last_seen in microseconds since the epoch>', so it
--     does not depend on the TimeZone or the window; a second or overlapping run finds the key and raise_alert adds
--     nothing new. Once the tracker reports and falls silent again, last_seen has moved and the new silence is a new
--     alert.
--  4. Silences that already raised are left out before the page is cut, and the package is read once per tenant
--     with a silent vehicle, never once per vehicle, so a full page always holds new silences and the next call
--     moves past it. Pages go oldest silence first.
--  5. The title carries the plate, the body the minutes of the window that applied, never a phone number. The
--     payload carries last_seen_at, last_fix_at, the fix's ignition and since (last_seen, the key the API reads).
--  6. When the latest fix's outside power (AVL 66, millivolts) is under alerts.settings.tracker_power_lost_volts, the
--     body starts with 'The tracker lost power.' and the payload adds reason 'power_lost' and power_mv, the reading.
--     A missing reading, one that is not a number, or one at or over the threshold changes nothing: it is never
--     guessed. The reason is settled when the alert is raised.
--  7. A machine path with no actor: its input is last_seen, which the listener writes, so no audit record.
drop function if exists alerts.job_tracker_silent(interval, integer);
create or replace function alerts.job_tracker_silent(p_silent_for interval default interval '30 minutes',
                                                     p_limit integer default 500,
                                                     p_parked_for interval default interval '3 hours')
returns table(raised integer, considered integer)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_s record;
    v_power_lost_mv integer;
begin
    if p_silent_for is null or p_silent_for not between interval '10 minutes' and interval '24 hours' then
        raise exception 'silent for 10 minutes to 24 hours' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'the limit is 1..1000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    if p_parked_for is null or p_parked_for not between p_silent_for and interval '24 hours' then
        raise exception 'parked for the silent window to 24 hours' using errcode = 'RD400', hint = 'parked_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select s.tracker_power_lost_volts * 1000 into v_power_lost_mv from alerts.settings s where s.id;
    raised := 0;
    considered := 0;

    for v_s in
        with candidate as materialized (
            select v.id as vehicle_id, v.tenant_id, v.plate, d.last_seen, l.time as last_fix_at, l.ignition,
                   case when jsonb_typeof(l.io -> '66') = 'number' then (l.io ->> '66')::numeric end as power_mv,
                   case when l.ignition = 1 then p_silent_for else p_parked_for end as window_for,
                   vd.effective_from,
                   'tracker_silent:' || v.id::text || ':'
                       || (extract(epoch from d.last_seen) * 1000000)::bigint::text as dedupe_key
            from fleet.vehicle_devices vd
            join fleet.vehicles v on v.id = vd.vehicle_id
            join devices.devices d on d.imei = vd.imei
            join telemetry.latest l on l.imei = d.imei
            where vd.effective_from <= now() - p_silent_for
              and (vd.effective_to is null or vd.effective_to > now())
              and v.status = 'active'
              and d.tenant_id = v.tenant_id and not d.quarantined and d.status <> 'retired'
              and d.last_seen < now() - p_silent_for
        ), fresh as materialized (
            select c.* from candidate c
            where c.effective_from <= now() - c.window_for
              and c.last_seen < now() - c.window_for
              and not exists (select 1 from alerts.alerts a
                              where a.tenant_id = c.tenant_id and a.dedupe_key = c.dedupe_key)
        ), gated as materialized (
            select tn.id from tenancy.tenants tn
            where tn.id in (select f.tenant_id from fresh f) and tn.status = 'active'
              and coalesce(billing.feature_enabled(tn.id, 'alerts'), false)
        )
        select f.vehicle_id, f.tenant_id, f.plate, f.last_seen, f.last_fix_at, f.ignition, f.dedupe_key,
               floor(extract(epoch from f.window_for) / 60)::integer as minutes,
               f.power_mv, coalesce(f.power_mv < v_power_lost_mv, false) as power_lost
        from fresh f
        join gated g on g.id = f.tenant_id
        order by f.last_seen, f.vehicle_id
        limit p_limit
    loop
        considered := considered + 1;
        if (select r.is_new from alerts.raise_alert(
                v_s.tenant_id, 'tracker_silent', 'warning', v_s.dedupe_key,
                v_s.plate || ': tracker silent',
                case when v_s.power_lost then 'The tracker lost power. ' else '' end
                    || 'No position for over ' || v_s.minutes::text || ' minutes.',
                v_s.vehicle_id, null,
                jsonb_build_object('last_seen_at', v_s.last_seen, 'last_fix_at', v_s.last_fix_at,
                                   'ignition', v_s.ignition, 'since', v_s.last_seen)
                    || case when v_s.power_lost
                            then jsonb_build_object('reason', 'power_lost', 'power_mv', v_s.power_mv)
                            else '{}'::jsonb end) r) then
            raised := raised + 1;
        end if;
    end loop;
    return next;
end $$;
