-- fleet.vehicle_set_status: mark a vehicle active, sold or retired.
-- Callers: rada_api.
-- Parameters: p_actor (member with vehicles_edit), p_tenant, p_vehicle, p_status.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 vehicle_not_found; RD400 status_invalid.
-- Invariants: leaving active closes the open device link and the open payment target as of now, so telemetry and
-- payments stop resolving to a vehicle that is gone; the windows are closed rather than deleted, so history
-- still answers "what was in force then". Audited and announced on the outbox.
create or replace function fleet.vehicle_set_status(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_status text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_v fleet.vehicles;
begin
    v_v := fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'vehicles_edit', true);
    if p_status not in ('active', 'sold', 'retired') then
        raise exception 'status must be active, sold or retired' using errcode = 'RD400', hint = 'status_invalid';
    end if;
    update fleet.vehicles v set status = p_status, updated_at = now() where v.id = p_vehicle;
    if p_status <> 'active' then
        update fleet.vehicle_devices d set effective_to = now()
        where d.vehicle_id = p_vehicle and d.effective_to is null and d.effective_from < now();
        delete from fleet.vehicle_devices d where d.vehicle_id = p_vehicle and d.effective_to is null;
        update fleet.vehicle_payment_targets t set effective_to = now()
        where t.vehicle_id = p_vehicle and t.effective_to is null and t.effective_from < now();
        delete from fleet.vehicle_payment_targets t where t.vehicle_id = p_vehicle and t.effective_to is null;
    end if;
    perform audit.record(p_actor, p_tenant, 'fleet.vehicle_status_set',
                         jsonb_build_object('vehicle_id', p_vehicle, 'status', p_status, 'was', v_v.status));
    perform core.events_append('vehicle:' || p_vehicle::text, 'fleet.vehicle_status_set',
                               jsonb_build_object('tenant_id', p_tenant, 'vehicle_id', p_vehicle, 'status', p_status));
end $$;
