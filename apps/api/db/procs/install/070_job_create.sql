-- install.job_create: schedule a technician against an open install request.
-- Callers: rada_api.
-- Parameters: p_actor (staff with technicians_edit), p_request, p_technician, p_scheduled_for.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied, fleet_not_allowed;
-- RD404 request_not_found, technician_unknown; RD409 request_closed, technician_unavailable, job_open;
-- RD400 scheduled_for_invalid.
-- Invariants: a technician needs a registered mobile device, because the job app signs in with one; a
-- technician whose fleets_allowed is set must include this tenant, so a contractor cannot be sent to a
-- customer they are not cleared for. One open job per request (jobs_one_open_per_request). The job copies the
-- request's vehicle, which may still be null if the customer has not created the vehicle yet; job_activate is
-- where that becomes a hard requirement. Audited and announced so the technician's phone can be notified.
create or replace function install.job_create(p_actor uuid, p_request uuid, p_technician uuid,
                                              p_scheduled_for timestamptz)
returns install.job_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_r install.requests;
    v_t install.technician_t;
    v_id uuid;
begin
    perform identity.assert_staff(p_actor, 'technicians_edit');
    select * into v_r from install.requests r where r.id = p_request for update;
    if v_r.id is null then
        raise exception 'no such request' using errcode = 'RD404', hint = 'request_not_found';
    end if;
    if v_r.status not in ('new', 'scheduled') then
        raise exception 'the request is %', v_r.status using errcode = 'RD409', hint = 'request_closed';
    end if;
    v_t := install.technician_row(p_technician);
    if v_t.user_id is null then
        raise exception 'no such technician' using errcode = 'RD404', hint = 'technician_unknown';
    end if;
    if not v_t.active or not v_t.has_device then
        raise exception 'the technician is inactive or has no registered device'
            using errcode = 'RD409', hint = 'technician_unavailable';
    end if;
    if v_t.fleets_allowed is not null and not (v_r.tenant_id = any(v_t.fleets_allowed)) then
        raise exception 'the technician is not cleared for this fleet'
            using errcode = 'RD403', hint = 'fleet_not_allowed';
    end if;
    if p_scheduled_for is null or p_scheduled_for > now() + interval '90 days'
       or p_scheduled_for < now() - interval '1 day' then
        raise exception 'schedule within the next 90 days' using errcode = 'RD400', hint = 'scheduled_for_invalid';
    end if;
    begin
        insert into install.jobs(tenant_id, request_id, vehicle_id, technician_id, scheduled_for, created_by)
        values (v_r.tenant_id, p_request, v_r.vehicle_id, p_technician, p_scheduled_for, p_actor)
        returning id into v_id;
    exception when unique_violation then
        raise exception 'a job for this request is already open' using errcode = 'RD409', hint = 'job_open';
    end;
    update install.requests r set status = 'scheduled', updated_at = now() where r.id = p_request;
    perform audit.record(p_actor, v_r.tenant_id, 'install.job_created',
                         jsonb_build_object('job_id', v_id, 'request_id', p_request, 'technician_id', p_technician,
                                            'scheduled_for', p_scheduled_for));
    perform core.events_append('install:' || p_request::text, 'install.job_created',
                               jsonb_build_object('tenant_id', v_r.tenant_id, 'job_id', v_id,
                                                  'technician_id', p_technician, 'plate', v_r.plate,
                                                  'scheduled_for', p_scheduled_for));
    return install.job_row(v_id);
end $$;
