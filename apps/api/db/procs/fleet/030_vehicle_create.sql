-- fleet.vehicle_create: add a vehicle to a tenant's fleet.
-- Callers: rada_api.
-- Parameters: p_actor (member with vehicles_edit), p_tenant, p_plate (normalised here), p_model.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 plate_invalid, model_invalid; RD409 plate_in_use.
-- Invariants: a plate belongs to one vehicle system-wide, which the unique index arbitrates; the insert is
-- caught so a race reports plate_in_use rather than a raw unique violation. Audited and announced on the outbox.
create or replace function fleet.vehicle_create(p_actor uuid, p_tenant uuid, p_plate text, p_model text default null)
returns fleet.vehicle_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_plate text;
    v_v fleet.vehicles;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'vehicles_edit');
    if not fleet.plate_ok(p_plate) then
        raise exception 'plate must be 2..16 letters, digits, spaces or dashes'
            using errcode = 'RD400', hint = 'plate_invalid';
    end if;
    if p_model is not null and length(btrim(p_model)) not between 1 and 60 then
        raise exception 'model must be 1..60 chars' using errcode = 'RD400', hint = 'model_invalid';
    end if;
    v_plate := fleet.plate_norm(p_plate);
    begin
        insert into fleet.vehicles(tenant_id, plate, model) values (p_tenant, v_plate, nullif(btrim(p_model), ''))
        returning * into v_v;
    exception when unique_violation then
        raise exception 'plate % already belongs to a vehicle', v_plate using errcode = 'RD409', hint = 'plate_in_use';
    end;
    perform audit.record(p_actor, p_tenant, 'fleet.vehicle_created',
                         jsonb_build_object('vehicle_id', v_v.id, 'plate', v_plate));
    perform core.events_append('vehicle:' || v_v.id::text, 'fleet.vehicle_created',
                               jsonb_build_object('tenant_id', p_tenant, 'vehicle_id', v_v.id, 'plate', v_plate));
    return fleet.vehicle_row(v_v);
end $$;
