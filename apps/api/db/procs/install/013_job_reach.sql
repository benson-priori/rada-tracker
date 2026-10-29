-- install.job_reach: the earliest time a technician's read of a job's unit may show (internal).
-- Callers: install.job_device_status, install.job_positions, after install.visible_job and
-- install.assert_checks_running, whose RLS context (bypass) this runs under.
-- Parameters: p_imei, the job's scanned unit.
-- Raises: nothing.
-- Invariants: the later of 15 minutes ago and the end of the unit's last link to a vehicle, so a unit that left a
-- vehicle shows nothing recorded before it left, which was that vehicle's. install.check_evidence needs no such
-- floor: every window it reads starts after the scan, and the scan refuses a unit with an open link. Served by
-- vehicle_devices_by_imei. Not security definer and granted to no role.
create or replace function install.job_reach(p_imei text)
returns timestamptz
language plpgsql stable
set search_path = pg_catalog, install
as $$
begin
    return greatest(now() - interval '15 minutes',
                    (select max(d.effective_to) from fleet.vehicle_devices d where d.imei = p_imei));
end $$;
