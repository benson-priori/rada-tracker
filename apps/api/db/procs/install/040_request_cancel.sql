-- install.request_cancel: withdraw an install request.
-- Callers: rada_api.
-- Parameters: p_actor, p_tenant (null means the staff path), p_request.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, not_staff;
-- RD409 job_in_progress.
-- Invariants: false when the request was not open, so a retry is safe. A request whose job has started is
-- refused: the technician may already be at the vehicle, and cancelling underneath them would leave a job with
-- no request. Cancel the job first. Audited.
create or replace function install.request_cancel(p_actor uuid, p_tenant uuid, p_request uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_id uuid;
    v_tenant uuid;
begin
    if p_tenant is null then
        perform identity.assert_staff(p_actor, 'customers_edit');
    else
        perform tenancy.assert_member(p_actor, p_tenant, 'vehicles_edit');
    end if;
    select r.tenant_id into v_tenant from install.requests r
    where r.id = p_request and r.status in ('new', 'scheduled') for update;
    if v_tenant is null then
        return false;
    end if;
    if exists (select 1 from install.jobs j where j.request_id = p_request and j.status = 'checks_running') then
        raise exception 'the technician has already started' using errcode = 'RD409', hint = 'job_in_progress';
    end if;
    update install.jobs j set status = 'cancelled', updated_at = now()
    where j.request_id = p_request and j.status = 'scheduled';
    update install.requests r set status = 'cancelled', updated_at = now() where r.id = p_request;
    perform audit.record(p_actor, v_tenant, 'install.request_cancelled', jsonb_build_object('request_id', p_request));
    return true;
end $$;
