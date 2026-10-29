-- install.assert_checks_running: the gate on a job's unit for the technician's check steps (internal).
-- Callers: install.job_identify, install.job_identify_get, install.job_check_begin, install.job_device_status,
-- install.job_positions, after install.visible_job, whose RLS context (bypass) this runs under.
-- Parameters: p_j, the job row install.visible_job returned.
-- Raises: RD409 job_state (not checks_running), job_no_device (nothing scanned), device_installed (the unit is now
-- fitted to a vehicle).
-- Invariants: a technician is never a member of the tenant, so these steps read and time a unit only while the
-- visit is running and the unit is not yet anyone's vehicle. fleet.link_device refuses a unit scanned on a running
-- job, so a fitted unit here is one linked by another path or before that rule; it is refused all the same, or
-- the technician would keep reading a vehicle's live position. Not security definer and granted to no role.
create or replace function install.assert_checks_running(p_j install.jobs)
returns void
language plpgsql stable
set search_path = pg_catalog, install
as $$
begin
    if p_j.status <> 'checks_running' then
        raise exception 'the job is %', p_j.status using errcode = 'RD409', hint = 'job_state';
    end if;
    if p_j.imei is null then
        raise exception 'scan a tracker first' using errcode = 'RD409', hint = 'job_no_device';
    end if;
    if exists (select 1 from fleet.vehicle_devices d where d.imei = p_j.imei and d.effective_to is null) then
        raise exception 'that tracker is now fitted to a vehicle' using errcode = 'RD409', hint = 'device_installed';
    end if;
end $$;
