-- trips.engine_attempt_failed: send a vehicle whose engine batch failed to the back of the work list.
-- Callers: rada_worker (the trip runner, after a batch failed for a reason of the vehicle's own, never an outage).
-- Parameters: p_vehicle.
-- Raises: RD404 vehicle_not_found.
-- Invariants: only updated_at moves, which is what trips.engine_work_list orders by, so a vehicle that fails every
-- time takes one slot per pass over the fleet instead of one in every page, and enough of them cannot starve the
-- rest. State, cursor and engine version are untouched, so the next attempt reads the same positions. A vehicle the
-- engine has never served gets the row trips.engine_apply would create (an empty state and no cursor), which the
-- engine reads as a fresh start and the work list still starts at its device link. Lifts RLS: the tenant comes
-- from the vehicle.
create or replace function trips.engine_attempt_failed(p_vehicle uuid)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_tenant uuid;
begin
    perform set_config('app.bypass_rls', 'on', true);
    select v.tenant_id into v_tenant from fleet.vehicles v where v.id = p_vehicle;
    if v_tenant is null then
        raise exception 'no such vehicle' using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;
    insert into trips.engine_states as s (vehicle_id, tenant_id) values (p_vehicle, v_tenant)
    on conflict (vehicle_id) do update set updated_at = now();
end $$;
