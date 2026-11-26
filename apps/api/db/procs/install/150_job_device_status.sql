-- install.job_device_status: the scanned unit of a job, its latest position, and the job's check windows.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician, or staff with technicians_view), p_job.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found; RD409 job_state, job_no_device,
-- device_installed.
-- Invariants: a technician is never a member of the tenant, so telemetry's own reads refuse them; this one reads
-- only the job's scanned unit, and only while the job is checks_running and the unit is not yet fitted
-- (install.assert_checks_running), so a technician learns nothing about any other device and nothing about this
-- one once the visit is over. Quarantined is the device's flag. The reach is install.job_reach: the later of 15
-- minutes ago and the end of the unit's last vehicle link. The latest report is the newest by device time, left
-- out while quarantined (job_positions leaves such rows out and check_evidence never counts them) and when
-- received before the reach; its position, ignition and voltage only when it was also recorded within the reach,
-- the reach of job_positions, so a unit moved from another vehicle never shows where that vehicle was, while its
-- times still show a tracker clock that is behind. "at" is the database's now(), the
-- clock the windows were started
-- on, so the caller measures each window against the same clock. Ignition is IO 239 and voltage_mv is IO 66
-- (external supply, millivolts), null when absent; speed is the report's GPS speed in km/h, held back with the
-- position. One row, with null position columns before the first report.
drop function if exists install.job_device_status(uuid, uuid);
create or replace function install.job_device_status(p_actor uuid, p_job uuid)
returns table(imei text, online boolean, last_seen timestamptz, sim_iccid text, attested_iccid text,
              attested_at timestamptz, quarantined boolean, "time" timestamptz, received_at timestamptz,
              lat double precision, lon double precision, sats integer, ignition integer, voltage_mv integer,
              speed integer, power_started_at timestamptz, ignition_started_at timestamptz,
              gps_started_at timestamptz, sim_started_at timestamptz, at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
    v_reach timestamptz;
begin
    v_j := install.visible_job(p_actor, p_job);
    perform install.assert_checks_running(v_j);
    v_reach := install.job_reach(v_j.imei);
    return query
        select d.imei, d.online, d.last_seen, d.sim_iccid, d.attested_iccid, d.attested_at, d.quarantined,
               l.time, l.received_at,
               case when l.near then l.lat end, case when l.near then l.lon end,
               case when l.near then l.sats end, case when l.near then l.ignition end,
               case when l.near and l.io->>'66' ~ '^[0-9]{1,9}$' then (l.io->>'66')::integer end,
               case when l.near then l.speed end,
               (select c.started_at from install.job_check_starts c
                where c.job_id = p_job and c.kind = 'power' and c.imei = d.imei),
               (select c.started_at from install.job_check_starts c
                where c.job_id = p_job and c.kind = 'ignition' and c.imei = d.imei),
               (select c.started_at from install.job_check_starts c
                where c.job_id = p_job and c.kind = 'gps' and c.imei = d.imei),
               (select c.started_at from install.job_check_starts c
                where c.job_id = p_job and c.kind = 'sim' and c.imei = d.imei),
               now()
        from devices.devices d
        left join lateral (
            select x.time, x.received_at, x.lat, x.lon, x.sats, x.ignition, x.speed, x.io,
                   x.time > v_reach as near
            from telemetry.latest x
            where x.imei = d.imei and not x.quarantined and x.received_at > v_reach
        ) l on true
        where d.imei = v_j.imei;
end $$;
