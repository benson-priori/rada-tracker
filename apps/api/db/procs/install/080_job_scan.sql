-- install.job_scan: the technician scans the tracker they are about to fit.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician), p_job, p_imei.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found, device_unknown; RD400 imei_invalid;
-- RD409 job_state, device_retired, device_faulty, device_installed, device_on_other_job.
-- Invariants: this is the step that goes wrong in the field, so every refusal has its own code and the
-- technician's screen can say what to do about it. A unit another tenant holds is answered exactly like one outside
-- inventory, before any check of its state, so a scan cannot tell whether another fleet has an IMEI or what it is
-- doing. Scanning the same IMEI again is a no-op that returns the job,
-- because the phone will retry. Scanning a different IMEI while checks_running replaces the first and clears
-- the recorded checks and their windows, because power, ignition, GPS and SIM were measured on the unit that is
-- now back in the bag; photos are kept, since they are of the vehicle. Audited.
create or replace function install.job_scan(p_actor uuid, p_job uuid, p_imei text)
returns install.job_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
    v_status text;
    v_owner uuid;
    v_quarantined boolean;
begin
    v_j := install.visible_job(p_actor, p_job, true, true);
    if v_j.status not in ('scheduled', 'checks_running') then
        raise exception 'the job is %', v_j.status using errcode = 'RD409', hint = 'job_state';
    end if;
    if p_imei is null or p_imei !~ '^[0-9]{15}$' then
        raise exception 'imei must be 15 digits' using errcode = 'RD400', hint = 'imei_invalid';
    end if;
    if v_j.imei = p_imei and v_j.status = 'checks_running' then
        return install.job_row(p_job);
    end if;
    select d.status, d.tenant_id, d.quarantined into v_status, v_owner, v_quarantined
    from devices.devices d where d.imei = p_imei;
    if v_status is null or (v_owner is not null and v_owner <> v_j.tenant_id) then
        raise exception 'that tracker is not in Rada inventory' using errcode = 'RD404', hint = 'device_unknown';
    end if;
    if v_status = 'retired' then
        raise exception 'that tracker is retired' using errcode = 'RD409', hint = 'device_retired';
    end if;
    if v_quarantined or v_status = 'tamper' then
        raise exception 'that tracker is flagged faulty' using errcode = 'RD409', hint = 'device_faulty';
    end if;
    if exists (select 1 from fleet.vehicle_devices d where d.imei = p_imei and d.effective_to is null) then
        raise exception 'that tracker is already fitted to a vehicle'
            using errcode = 'RD409', hint = 'device_installed';
    end if;
    if exists (select 1 from install.jobs j
               where j.imei = p_imei and j.status = 'checks_running' and j.id <> p_job) then
        raise exception 'that tracker is scanned on another job'
            using errcode = 'RD409', hint = 'device_on_other_job';
    end if;
    if v_j.imei is not null and v_j.imei <> p_imei then
        delete from install.job_checks c where c.job_id = p_job;
        delete from install.job_check_starts c where c.job_id = p_job;
    end if;
    update install.jobs j
    set imei = p_imei, status = 'checks_running', started_at = coalesce(j.started_at, now()), updated_at = now()
    where j.id = p_job;
    perform audit.record(p_actor, v_j.tenant_id, 'install.job_scanned',
                         jsonb_build_object('job_id', p_job, 'imei', p_imei, 'was', v_j.imei));
    return install.job_row(p_job);
end $$;
