-- install.job_identify: queue a getinfo on the scanned tracker so the technician can confirm it answers.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician), p_job.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found, device_unknown; RD409 job_state,
-- job_no_device, device_installed, device_retired.
-- Invariants: returns the command id, which the technician's app polls through install.job_identify_get. The
-- queue is the listener's normal one, so an identify behaves exactly like any other command, including its
-- timeout. Calling it twice returns the same queued command rather than filling the queue. The gate is the one
-- every technician step on the unit shares (install.assert_checks_running), so a unit fitted by another path is
-- refused here too.
create or replace function install.job_identify(p_actor uuid, p_job uuid)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
begin
    v_j := install.visible_job(p_actor, p_job, true);
    perform install.assert_checks_running(v_j);
    return devices.enqueue_identify(v_j.imei, p_actor);
end $$;
