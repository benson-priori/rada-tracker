-- fleet.vehicle_unlink_device: take the tracker off a vehicle as of now.
-- Callers: rada_api.
-- Parameters: p_actor (member with vehicles_edit), p_tenant, p_vehicle.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 vehicle_not_found.
-- Invariants: false when there was no open link, so a retry is safe. A link that opened in the future is
-- deleted rather than closed, because a window that ends before it starts is not a fact about the world.
create or replace function fleet.vehicle_unlink_device(p_actor uuid, p_tenant uuid, p_vehicle uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_old fleet.vehicle_devices;
begin
    perform fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'vehicles_edit', true);
    select * into v_old from fleet.vehicle_devices d where d.vehicle_id = p_vehicle and d.effective_to is null for update;
    if v_old.id is null then
        return false;
    end if;
    if v_old.effective_from >= now() then
        delete from fleet.vehicle_devices d where d.id = v_old.id;
    else
        update fleet.vehicle_devices d set effective_to = now() where d.id = v_old.id;
    end if;
    perform audit.record(p_actor, p_tenant, 'fleet.device_unlinked',
                         jsonb_build_object('vehicle_id', p_vehicle, 'imei', v_old.imei));
    perform core.events_append('vehicle:' || p_vehicle::text, 'fleet.device_unlinked',
                               jsonb_build_object('tenant_id', p_tenant, 'vehicle_id', p_vehicle, 'imei', v_old.imei));
    return true;
end $$;
