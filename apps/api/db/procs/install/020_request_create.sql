-- install.request_create: a customer asks for a tracker to be fitted to a plate.
-- Callers: rada_api.
-- Parameters: p_actor (member with vehicles_edit), p_tenant, p_plate, p_contact_phone, p_notes.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 plate_invalid, phone_invalid, notes_invalid; RD409 request_open.
-- Invariants: the plate may not be a vehicle yet, which is the normal case for a new customer; when it already
-- names a vehicle of this tenant the request is linked to it, and job_activate needs that link. One open
-- request per plate across the system, so two tenants cannot both claim the same plate is theirs to fit.
-- Audited and announced on the outbox so staff see the request without polling.
create or replace function install.request_create(p_actor uuid, p_tenant uuid, p_plate text, p_contact_phone text,
                                                  p_notes text default null)
returns install.request_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_plate text;
    v_vehicle uuid;
    v_id uuid;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'vehicles_edit');
    if not fleet.plate_ok(p_plate) then
        raise exception 'plate must be 2..16 letters, digits, spaces or dashes'
            using errcode = 'RD400', hint = 'plate_invalid';
    end if;
    if not identity.phone_ok(p_contact_phone) then
        raise exception 'contact phone must be +254 and 9 digits' using errcode = 'RD400', hint = 'phone_invalid';
    end if;
    if p_notes is not null and length(p_notes) > 500 then
        raise exception 'notes are at most 500 chars' using errcode = 'RD400', hint = 'notes_invalid';
    end if;
    v_plate := fleet.plate_norm(p_plate);
    select v.id into v_vehicle from fleet.vehicles v where v.plate = v_plate and v.tenant_id = p_tenant;
    begin
        insert into install.requests(tenant_id, vehicle_id, plate, contact_phone, notes, created_by)
        values (p_tenant, v_vehicle, v_plate, p_contact_phone, nullif(btrim(p_notes), ''), p_actor)
        returning id into v_id;
    exception when unique_violation then
        raise exception 'an install request for % is already open', v_plate
            using errcode = 'RD409', hint = 'request_open';
    end;
    perform audit.record(p_actor, p_tenant, 'install.request_created',
                         jsonb_build_object('request_id', v_id, 'plate', v_plate, 'vehicle_id', v_vehicle));
    perform core.events_append('install:' || v_id::text, 'install.request_created',
                               jsonb_build_object('tenant_id', p_tenant, 'request_id', v_id, 'plate', v_plate));
    return install.request_row(v_id);
end $$;
