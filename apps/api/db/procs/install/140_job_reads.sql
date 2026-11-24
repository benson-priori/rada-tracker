-- install.job_get: one job, for its technician or for staff.
-- Callers: rada_api.
-- Parameters: p_actor, p_job.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found.
-- Invariants: visibility is install.visible_job, so anything the actor may not see is job_not_found.
create or replace function install.job_get(p_actor uuid, p_job uuid)
returns install.job_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
begin
    perform install.visible_job(p_actor, p_job);
    return install.job_row(p_job);
end $$;

-- install.jobs_list: one page of the jobs a technician must do, or of every job for staff.
-- Callers: rada_api.
-- Parameters: p_actor, p_filter: status, technician_id, from, to, q (any part of the plate or the IMEI),
-- limit (held to 1..500, default 100), offset.
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied; RD400 filter_invalid.
-- Invariants: who reaches which jobs is install.jobs_scope. Ordered by the scheduled time, soonest first, because
-- that is the order the day happens in.
create or replace function install.jobs_list(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns setof install.job_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_f jsonb;
    v_limit integer;
begin
    v_f := install.jobs_scope(p_actor, p_filter);
    v_limit := greatest(1, least(coalesce((v_f ->> 'limit')::integer, 100), 500));

    return query
        select (install.job_row(j.id)).*
        from install.jobs_matching(v_f, v_limit, core.page_offset(v_f)) j
        order by j.scheduled_for, j.id;
end $$;

-- install.job_checks_list, install.job_photos_list: what was measured and what was photographed.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician or staff with technicians_view), p_job.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found.
-- Invariants: read-only; a photo row is metadata, never an image.
create or replace function install.job_checks_list(p_actor uuid, p_job uuid)
returns setof install.job_check_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
begin
    perform install.visible_job(p_actor, p_job);
    return query
        select c.id, c.job_id, c.kind, c.result, c.value, c.at, c.by_user
        from install.job_checks c where c.job_id = p_job order by c.at desc;
end $$;

create or replace function install.job_photos_list(p_actor uuid, p_job uuid)
returns setof install.job_photo_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
begin
    perform install.visible_job(p_actor, p_job);
    return query
        select p.id, p.job_id, p.kind, p.storage_key, p.sha256, p.bytes, p.content_type, p.at
        from install.job_photos p where p.job_id = p_job order by p.at desc;
end $$;

-- install.job_cancel: staff drop a scheduled visit before the technician starts.
-- Callers: rada_api.
-- Parameters: p_actor (staff with technicians_edit), p_job, p_reason.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found; RD409 job_state; RD400 reason_invalid.
-- Invariants: only while scheduled, because once the technician has scanned a tracker the honest end is
-- job_return with its reason. The request reopens. Audited.
create or replace function install.job_cancel(p_actor uuid, p_job uuid, p_reason text)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
begin
    v_j := install.visible_job(p_actor, p_job, true, true);
    if v_j.status = 'cancelled' then
        return false;
    end if;
    if v_j.status <> 'scheduled' then
        raise exception 'the job is %', v_j.status using errcode = 'RD409', hint = 'job_state';
    end if;
    if p_reason is null or length(btrim(p_reason)) not between 1 and 200 then
        raise exception 'a reason of 1..200 chars is required' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    update install.jobs j set status = 'cancelled', return_reason = btrim(p_reason), updated_at = now()
    where j.id = p_job;
    update install.requests r set status = 'new', updated_at = now() where r.id = v_j.request_id;
    perform audit.record(p_actor, v_j.tenant_id, 'install.job_cancelled',
                         jsonb_build_object('job_id', p_job, 'reason', btrim(p_reason)));
    return true;
end $$;
