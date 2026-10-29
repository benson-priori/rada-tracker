-- install.visible_job: load a job the actor may see or act on, and set the RLS context for the calling
-- procedure.
-- Callers: procedures only (every job procedure in this schema).
-- Parameters: p_actor, p_job, p_write (true when the caller is about to change the job), p_lock.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found.
-- Invariants: a technician may see and act on their own jobs only; staff need technicians_view to read and
-- technicians_edit to write; anything else is job_not_found, so a job id cannot be probed. The context is
-- bypass, not a tenant, because a technician is never a member of the tenant whose vehicle they are working on,
-- so every procedure here must filter by the job id it was given rather than relying on a policy. That is why
-- the job row is loaded once, here, and passed on.
create or replace function install.visible_job(p_actor uuid, p_job uuid, p_write boolean default false,
                                               p_lock boolean default false)
returns install.jobs
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_kind text;
    v_j install.jobs;
begin
    v_kind := identity.actor_kind(p_actor);
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    if p_lock then
        select * into v_j from install.jobs j where j.id = p_job for update;
    else
        select * into v_j from install.jobs j where j.id = p_job;
    end if;
    if v_j.id is null then
        raise exception 'no such job' using errcode = 'RD404', hint = 'job_not_found';
    end if;
    if v_kind = 'technician' then
        if v_j.technician_id <> p_actor then
            raise exception 'no such job' using errcode = 'RD404', hint = 'job_not_found';
        end if;
    elsif v_kind = 'staff' then
        if not identity.staff_has(p_actor, case when p_write then 'technicians_edit' else 'technicians_view' end) then
            raise exception 'no such job' using errcode = 'RD404', hint = 'job_not_found';
        end if;
    else
        raise exception 'no such job' using errcode = 'RD404', hint = 'job_not_found';
    end if;
    return v_j;
end $$;
