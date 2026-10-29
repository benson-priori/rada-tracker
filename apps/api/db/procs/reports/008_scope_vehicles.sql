-- reports.scope_vehicles: the vehicles a report covers for this reader (internal).
-- Callers: reports.fleet_days and reports.vehicle_days, so a fleet total is always the sum of its vehicle rows.
-- Parameters: p_m (the membership from tenancy.assert_member), p_from, p_to (operating days, both included).
-- Invariants: the tenant's active vehicles, plus any sold or retired one with a trip in the range, so a past week
-- keeps the vehicle that drove it; a scoped member gets only the plates in their scope (E1).
create or replace function reports.scope_vehicles(p_m tenancy.membership_t, p_from date, p_to date)
returns table(vehicle_id uuid, plate text)
language sql stable
set search_path = pg_catalog
as $$
    select v.id, v.plate
    from fleet.vehicles v
    where v.tenant_id = (p_m).tenant_id
      and ((p_m).vehicle_scope is null or v.plate = any((p_m).vehicle_scope))
      and (v.status = 'active'
           or exists (select 1 from trips.trips t
                      where t.vehicle_id = v.id and t.operating_day between p_from and p_to))
$$;
