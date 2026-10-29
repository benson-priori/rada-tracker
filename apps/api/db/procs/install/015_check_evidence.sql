-- install.check_evidence: whether telemetry proves a safety check of a job, and if not, why (internal).
-- Callers: install.job_record_check, before it stores a pass, and install.job_activate, before the job goes live,
-- so a pass is held to one rule wherever it is asserted.
-- Parameters: p_job, p_kind (power | ignition | gps | sim).
-- Returns: 'proven', or the reason it is not: not_begun (no window for the job's current unit), no_report, no_fix,
-- no_on_off, quarantined, not_attested, sim_mismatch, unproven (anything else, so the answer fails closed).
-- Reads, under the caller's RLS context (install.visible_job sets bypass): install.jobs, install.job_check_starts,
-- telemetry.positions, devices.devices. Not security definer and granted to no role.
-- Invariants: "since the start" is the server's clock, positions.received_at, because a device clock can be wrong
-- and a buffered backlog flushed on connect carries old times: a fix recorded more than 120 s before the start
-- proves nothing even when it arrives after it. A report counts when it is not quarantined, arrived within 15
-- minutes of the start, and was recorded no earlier than 120 s before it. Ignition needs off, then on, then off,
-- in the device's order of records; the report that arrived last in the 120 s before the start seeds the first
-- off, and nothing older does, so a vehicle already running cannot pass on a stale off. The SIM must have been
-- attested since the start and match inventory. The time limits of each check are the API's; this is the floor.
create or replace function install.check_evidence(p_job uuid, p_kind text)
returns text
language sql stable
set search_path = pg_catalog
as $$
    with s as (
        select c.imei, c.started_at as at, c.started_at + interval '15 minutes' as until
        from install.job_check_starts c
        join install.jobs j on j.id = c.job_id and j.imei = c.imei
        where c.job_id = p_job and c.kind = p_kind
    ), fresh as (
        select p.time, p.seq, p.sats, p.lat, p.lon, p.io
        from s
        join telemetry.positions p on p.imei = s.imei
        where p.time >= s.at - interval '120 seconds' and p.time <= s.until + interval '5 minutes'
          and p.received_at >= s.at and p.received_at <= s.until
          and not p.quarantined
    ), seed as (
        select p.time, p.seq, p.io
        from s
        join telemetry.positions p on p.imei = s.imei
        where p.time >= s.at - interval '120 seconds' and p.time <= s.at + interval '5 minutes'
          and p.received_at >= s.at - interval '120 seconds' and p.received_at < s.at
          and not p.quarantined and p.io->>'239' ~ '^[0-9]{1,9}$'
        order by p.received_at desc, p.time desc, p.seq desc
        limit 1
    ), switches as (
        select x.time, x.seq, (x.io->>'239')::integer <> 0 as on_
        from (select time, seq, io from seed
              union all
              select time, seq, io from fresh where io->>'239' ~ '^[0-9]{1,9}$') x
    ), edges as (
        select on_, row_number() over (order by time, seq) as n
        from (select on_, time, seq, lag(on_) over (order by time, seq) as prev from switches) w
        where prev is distinct from on_
    )
    select coalesce(case
        when not exists (select 1 from s) then 'not_begun'
        when p_kind = 'power' then
            case when exists (select 1 from fresh) then 'proven' else 'no_report' end
        when p_kind = 'gps' then
            case when exists (select 1 from fresh f where f.sats >= 4 and (f.lat, f.lon) <> (0::float8, 0::float8))
                 then 'proven' else 'no_fix' end
        when p_kind = 'ignition' then
            case when exists (select 1 from edges a
                              join edges b on b.n = a.n + 1
                              join edges c on c.n = a.n + 2
                              where not a.on_ and b.on_ and not c.on_)
                 then 'proven' else 'no_on_off' end
        when p_kind = 'sim' then
            (select case when d.quarantined then 'quarantined'
                         when d.attested_at is null or d.attested_at < s.at then 'not_attested'
                         when d.attested_iccid is distinct from d.sim_iccid then 'sim_mismatch'
                         else 'proven' end
             from s join devices.devices d on d.imei = s.imei)
    end, 'unproven')
$$;
