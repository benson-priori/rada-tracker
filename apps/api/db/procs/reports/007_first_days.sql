-- reports.first_days: the first operating day each of the fleet's dated pages has anything on, so a page can be
-- walked back to its earliest entry and no further.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: always one row. trips_from is the first day with a closed trip, payments_from the first with a payment
-- or a cash hand-in, reports_from the first with any of those or an odometer reading; null when there is none yet.
-- A scoped member's days come from their plates only (E1). payments_from is null, and reports_from leaves money out,
-- unless payments.sees_money (Q11). Trips are read from trips.vehicle_days, one row per vehicle-day. Read only.
create or replace function reports.first_days(p_actor uuid, p_tenant uuid)
returns table(trips_from date, payments_from date, reports_from date)
language plpgsql volatile
security definer set search_path = pg_catalog, reports
as $$
declare
    v_m tenancy.membership_t;
    v_scope uuid[];
    v_odometer date;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    if v_m.vehicle_scope is not null then
        v_scope := array(select v.id from fleet.vehicles v
                         where v.tenant_id = p_tenant and v.plate = any(v_m.vehicle_scope));
    end if;
    select min(d.operating_day) into trips_from
    from trips.vehicle_days d
    where d.tenant_id = p_tenant and d.trips > 0 and (v_scope is null or d.vehicle_id = any(v_scope));
    select min(o.operating_day) into v_odometer
    from trips.odometer_days o
    where o.tenant_id = p_tenant and (v_scope is null or o.vehicle_id = any(v_scope));
    if payments.sees_money(v_m) then
        if v_scope is null then
            select min(p.operating_day) into payments_from
            from payments.payments p where p.tenant_id = p_tenant;
        else
            select min(p.operating_day) into payments_from
            from payments.payments p where p.tenant_id = p_tenant and p.vehicle_id = any(v_scope);
        end if;
        select least(payments_from, min(c.operating_day)) into payments_from
        from payments.cash_handins c
        where c.tenant_id = p_tenant and (v_scope is null or c.vehicle_id = any(v_scope));
    end if;
    reports_from := least(trips_from, payments_from, v_odometer);
    return next;
end $$;
