-- install.job_identify_get: the reply to the job's identify, for the technician's phone to poll.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician, or staff with technicians_view), p_job, p_id (the command id
-- install.job_identify returned).
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found, command_not_found; RD409 job_state,
-- job_no_device, device_installed.
-- Invariants: devices.get_command admits staff and members only, and a technician is never a member, so the reply
-- is read here, under the gate of the job's other reads (install.assert_checks_running). Only an identify of the
-- job's unit is returned: an install getinfo queued by the job's technician (or by the staff user reading it).
-- Anything else, an owner's command on the same unit or another technician's identify, is command_not_found, the
-- same as an id that does not exist. devices.enqueue_identify reuses a queued identify only for the user who
-- queued it, so the id job_identify returns is always one this read admits. Status, response and times only.
create or replace function install.job_identify_get(p_actor uuid, p_job uuid, p_id bigint)
returns table(status text, response text, created_at timestamptz, sent_at timestamptz, answered_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
begin
    v_j := install.visible_job(p_actor, p_job);
    perform install.assert_checks_running(v_j);
    return query
        select c.status, c.response, c.created_at, c.sent_at, c.answered_at
        from devices.commands c
        where c.id = p_id and c.imei = v_j.imei and c.source = 'install' and c.command = 'getinfo'
          and (c.actor = v_j.technician_id or c.actor = p_actor);
    if not found then
        raise exception 'no such command' using errcode = 'RD404', hint = 'command_not_found';
    end if;
end $$;
