-- payments.cash_handin_get: the cash recorded for a vehicle and operating day, with the version a correction
-- must state.
-- Callers: rada_api.
-- Parameters: p_actor (member with payments_view), p_tenant, p_vehicle, p_day.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 vehicle_not_found; then RD403 feature_off (the package lacks payments).
-- Invariants: zero rows when nothing is recorded, which is the null version payments.cash_handin_set then
-- expects. Scope-aware through fleet.visible_vehicle, so a vehicle outside the member's scope is not found.
create or replace function payments.cash_handin_get(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_day date)
returns setof payments.cash_handin_t
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_plate text;
begin
    v_plate := (fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'payments_view', false)).plate;
    perform billing.require_feature(p_tenant, 'payments');
    return query
        select c.id, c.tenant_id, c.vehicle_id, v_plate, c.operating_day, c.amount_cents, c.note, c.by_user,
               c.updated_at, c.version
        from payments.cash_handins c
        where c.vehicle_id = p_vehicle and c.operating_day = p_day;
end $$;
