-- fleet.vehicle_row: project a vehicle onto fleet.vehicle_t, with the device link and payment target currently
-- in force flattened onto it so a list view costs one call.
-- Callers: procedures only, after the caller established its RLS context.
-- Parameters: the vehicle row.
-- Raises: nothing.
-- Invariants: read-only. "In force" means the row whose window is open (effective_to is null), which is the row
-- the unique partial indexes guarantee is at most one.
create or replace function fleet.vehicle_row(v fleet.vehicles)
returns fleet.vehicle_t
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select (v.id, v.tenant_id, v.plate, v.model, v.seats, v.status,
            d.imei, d.effective_from,
            t.kind,
            case t.kind when 'till' then t.till when 'paybill' then t.paybill || '/' || t.account_ref end,
            v.created_at)::fleet.vehicle_t
    from (select 1) one
    left join fleet.vehicle_devices d on d.vehicle_id = v.id and d.effective_to is null
    left join fleet.vehicle_payment_targets t on t.vehicle_id = v.id and t.effective_to is null
$$;
