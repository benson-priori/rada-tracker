-- fleet.vehicle_link_device: the tenant path for putting a tracker on a vehicle.
-- Callers: rada_api.
-- Parameters: p_actor (member with vehicles_edit), p_tenant, p_vehicle, p_imei, p_effective_from (defaults to
-- now(), never in the past).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 vehicle_not_found, device_not_found; RD400 imei_invalid, effective_from_invalid; RD409 device_in_use,
-- device_retired, device_on_other_job (the unit is scanned on an install job still running checks).
-- Invariants: the membership and the vehicle's visibility are checked here, the link rules live in
-- fleet.link_device so the technician path through install.job_activate cannot diverge from this one. Linking
-- the device that is already on the vehicle writes no audit row, because nothing changed.
create or replace function fleet.vehicle_link_device(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_imei text,
                                                     p_effective_from timestamptz default null)
returns fleet.vehicle_device_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_was text;
    v_new fleet.vehicle_devices;
begin
    perform fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'vehicles_edit', true);
    select d.imei into v_was from fleet.vehicle_devices d where d.vehicle_id = p_vehicle and d.effective_to is null;
    v_new := fleet.link_device(p_tenant, p_vehicle, p_imei, p_actor, p_effective_from);
    if v_was is distinct from p_imei then
        perform audit.record(p_actor, p_tenant, 'fleet.device_linked',
                             jsonb_build_object('vehicle_id', p_vehicle, 'imei', p_imei, 'was', v_was,
                                                'effective_from', v_new.effective_from));
        perform core.events_append('vehicle:' || p_vehicle::text, 'fleet.device_linked',
                                   jsonb_build_object('tenant_id', p_tenant, 'vehicle_id', p_vehicle,
                                                      'imei', p_imei, 'effective_from', v_new.effective_from));
    end if;
    return (v_new.id, v_new.vehicle_id, v_new.imei, v_new.effective_from, v_new.effective_to, v_new.linked_by,
            v_new.created_at)::fleet.vehicle_device_t;
end $$;
