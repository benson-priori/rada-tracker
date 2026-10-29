-- install.job_return: the honest end of a visit where the install could not be completed.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician, or staff with technicians_edit), p_job, p_reason.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found; RD409 job_state; RD400 reason_invalid.
-- Invariants: the job keeps its checks and photos, because why a visit failed is worth more than a tidy table.
-- The scanned tracker is released: the job no longer holds it, so another job can scan it. The request reopens
-- so staff can schedule a second visit. A live job cannot be returned: that is an uninstall, which is a
-- different thing and not in this module. Audited and announced on the outbox.
create or replace function install.job_return(p_actor uuid, p_job uuid, p_reason text)
returns install.job_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
begin
    v_j := install.visible_job(p_actor, p_job, true, true);
    if v_j.status = 'returned' then
        return install.job_row(p_job);
    end if;
    if v_j.status not in ('scheduled', 'checks_running') then
        raise exception 'the job is %', v_j.status using errcode = 'RD409', hint = 'job_state';
    end if;
    if p_reason is null or length(btrim(p_reason)) not between 1 and 200 then
        raise exception 'a reason of 1..200 chars is required' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    update install.jobs j
    set status = 'returned', returned_at = now(), return_reason = btrim(p_reason), updated_at = now()
    where j.id = p_job;
    update install.requests r set status = 'new', updated_at = now() where r.id = v_j.request_id;
    perform audit.record(p_actor, v_j.tenant_id, 'install.job_returned',
                         jsonb_build_object('job_id', p_job, 'imei', v_j.imei, 'reason', btrim(p_reason)));
    perform core.events_append('install:' || v_j.request_id::text, 'install.job_returned',
                               jsonb_build_object('tenant_id', v_j.tenant_id, 'job_id', p_job, 'imei', v_j.imei,
                                                  'reason', btrim(p_reason)));
    return install.job_row(p_job);
end $$;
