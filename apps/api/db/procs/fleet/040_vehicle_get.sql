-- fleet.vehicle_get: one vehicle of a tenant, with its current device and payment target.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view, a support grant included), p_tenant, p_vehicle.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 vehicle_not_found.
-- Invariants: visibility and the RLS context come from fleet.visible_vehicle.
create or replace function fleet.vehicle_get(p_actor uuid, p_tenant uuid, p_vehicle uuid)
returns fleet.vehicle_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
begin
    return fleet.vehicle_row(fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'fleet_view'));
end $$;
