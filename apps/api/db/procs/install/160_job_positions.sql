-- install.job_positions: the recent positions of a job's scanned unit, for the ignition check.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician, or staff with technicians_view), p_job, p_since (a time cursor, null
-- for the whole reach).
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found; RD409 job_state, job_no_device,
-- device_installed.
-- Invariants: the same gate as install.job_device_status (install.assert_checks_running: the job's unit only,
-- only while checks_running and not yet fitted to a vehicle). The reach is install.job_reach whatever p_since
-- says: the last 15 minutes of device time, and nothing before the end of the unit's last vehicle link, so a unit
-- that left a vehicle never shows that vehicle's positions. A page is 500 rows, ordered by (time,
-- seq); when the limit falls inside a group of rows sharing one time the whole group is returned, so a cursor on
-- the last time never skips a row. Quarantined rows are left out: they prove nothing. received_at is returned
-- because a check counts a report from when the server received it (install.check_evidence). Ignition is IO 239
-- and voltage_mv IO 66, null when absent; speed is the GPS speed in km/h. Uses the leading columns of
-- positions_dedupe (imei, time, ...).
drop function if exists install.job_positions(uuid, uuid, timestamptz);
create or replace function install.job_positions(p_actor uuid, p_job uuid, p_since timestamptz)
returns table("time" timestamptz, lat double precision, lon double precision, sats integer, ignition integer,
              voltage_mv integer, received_at timestamptz, speed integer)
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
    v_after timestamptz;
    v_cut timestamptz;
begin
    v_j := install.visible_job(p_actor, p_job);
    perform install.assert_checks_running(v_j);
    v_after := greatest(coalesce(p_since, '-infinity'::timestamptz), install.job_reach(v_j.imei));
    select p.time into v_cut
    from telemetry.positions p
    where p.imei = v_j.imei and p.time > v_after and not p.quarantined
    order by p.time
    limit 1 offset 499;
    if not found then
        v_cut := 'infinity'::timestamptz;
    end if;
    return query
        select p.time, p.lat, p.lon, p.sats,
               case when p.io->>'239' ~ '^[0-9]{1,9}$' then (p.io->>'239')::integer end,
               case when p.io->>'66' ~ '^[0-9]{1,9}$' then (p.io->>'66')::integer end,
               p.received_at, p.speed
        from telemetry.positions p
        where p.imei = v_j.imei and p.time > v_after and p.time <= v_cut and not p.quarantined
        order by p.time, p.seq;
end $$;
