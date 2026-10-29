-- fleet.payment_target_current: the payment target in force for a vehicle.
-- Callers: rada_api.
-- Parameters: p_actor (member with payments_view), p_tenant, p_vehicle.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 vehicle_not_found.
-- Invariants: a null composite when the vehicle has no target in force, which is a normal state for a vehicle
-- that has not been commissioned yet.
create or replace function fleet.payment_target_current(p_actor uuid, p_tenant uuid, p_vehicle uuid)
returns fleet.payment_target_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_row fleet.payment_target_t;
begin
    perform fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'payments_view');
    select t.id, t.vehicle_id, t.kind, t.till, t.paybill, t.account_ref, t.effective_from, t.effective_to,
           t.set_by, t.created_at
    into v_row
    from fleet.vehicle_payment_targets t
    where t.vehicle_id = p_vehicle and t.effective_to is null;
    return v_row;
end $$;

-- fleet.payment_targets_list: every payment target a vehicle has had, newest first, so an owner can see when the
-- till changed and who changed it.
-- Callers: rada_api.
-- Parameters: p_actor (member with payments_view), p_tenant, p_vehicle.
-- Raises: the same as payment_target_current.
-- Invariants: read-only; the history is never rewritten, only closed.
create or replace function fleet.payment_targets_list(p_actor uuid, p_tenant uuid, p_vehicle uuid)
returns setof fleet.payment_target_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
begin
    perform fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'payments_view');
    return query
        select t.id, t.vehicle_id, t.kind, t.till, t.paybill, t.account_ref, t.effective_from, t.effective_to,
               t.set_by, t.created_at
        from fleet.vehicle_payment_targets t
        where t.vehicle_id = p_vehicle
        order by t.effective_from desc;
end $$;
