-- install.job_check_begin: start the window of one safety check on the database's clock.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician), p_job, p_kind (power | ignition | gps | sim), p_restart (true moves
-- the start to now).
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found; RD409 job_state, job_no_device,
-- device_installed (install.assert_checks_running); RD400 check_kind_invalid, restart_invalid.
-- Invariants: the window's start is now(), never the caller's time, so a client cannot choose how long a check had
-- or reuse evidence from before the unit was mounted. Without p_restart a repeated call returns the stored start,
-- because the phone will retry; with it the start moves to now and that kind's recorded check is dropped, since
-- it was measured in the old window. A window belongs to the scanned unit: a rescan of another unit drops every
-- start (install.job_scan). Audited.
create or replace function install.job_check_begin(p_actor uuid, p_job uuid, p_kind text, p_restart boolean)
returns timestamptz
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
    v_at timestamptz;
begin
    v_j := install.visible_job(p_actor, p_job, true, true);
    perform install.assert_checks_running(v_j);
    if p_kind is null or p_kind not in ('power', 'ignition', 'gps', 'sim') then
        raise exception 'only power, ignition, gps and sim have a window'
            using errcode = 'RD400', hint = 'check_kind_invalid';
    end if;
    if p_restart is null then
        raise exception 'say whether the window restarts' using errcode = 'RD400', hint = 'restart_invalid';
    end if;
    select c.started_at into v_at from install.job_check_starts c
    where c.job_id = p_job and c.kind = p_kind and c.imei = v_j.imei;
    if v_at is not null and not p_restart then
        return v_at;
    end if;
    insert into install.job_check_starts(tenant_id, job_id, kind, imei, started_at, by_user)
    values (v_j.tenant_id, p_job, p_kind, v_j.imei, now(), p_actor)
    on conflict (job_id, kind) do update
        set imei = excluded.imei, started_at = excluded.started_at, by_user = excluded.by_user
    returning started_at into v_at;
    delete from install.job_checks c where c.job_id = p_job and c.kind = p_kind;
    perform audit.record(p_actor, v_j.tenant_id, 'install.job_check_begun',
                         jsonb_build_object('job_id', p_job, 'kind', p_kind, 'imei', v_j.imei,
                                            'restart', p_restart));
    return v_at;
end $$;
