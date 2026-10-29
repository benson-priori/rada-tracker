-- billing.block_joiners: the vehicles that joined a tenant inside a block and are not new (internal).
-- Callers: billing.lines_for, for arrears at a period start and additions at a mark.
-- Parameters: p_tenant, p_from and p_to (the block, [00:00 Nairobi on p_from, 00:00 on p_to)).
-- Returns: each vehicle of the tenant with no device link at the block's start and a link starting inside it, unless
-- it is new. A vehicle is not new when a link of the tenant for the same vehicle, the same plate or the same device
-- overlaps the lookback before its first link in the block, up to the block's start. Links inside the block never
-- make it not new, so a swap or a relink while installing keeps its first block free.
-- Invariants: not security definer. A vehicle belongs to one tenant for life, so every read is by the tenant, on
-- fleet.vehicle_devices_by_tenant. plpgsql because it calls fleet (REVIEW.md: a fresh build creates billing first).
create or replace function billing.block_joiners(p_tenant uuid, p_from date, p_to date)
returns table(vehicle_id uuid)
language plpgsql stable
set search_path = pg_catalog
as $$
begin
    return query
    with b as (
        select billing.day_start(p_from) as bs, billing.day_start(p_to) as be,
               (select s.new_lookback_days from billing.settings s) * interval '1 day' as lookback
    ), firsts as (
        select distinct on (d.vehicle_id) d.vehicle_id, d.imei, d.effective_from as s0, v.plate
        from b
        join fleet.vehicle_devices d on d.tenant_id = p_tenant and d.effective_from >= b.bs and d.effective_from < b.be
        join fleet.vehicles v on v.id = d.vehicle_id
        order by d.vehicle_id, d.effective_from
    )
    select f.vehicle_id
    from firsts f cross join b
    where not exists (select 1 from fleet.vehicle_devices d
                      where d.tenant_id = p_tenant and d.vehicle_id = f.vehicle_id and d.effective_from <= b.bs
                        and (d.effective_to is null or d.effective_to > b.bs))
      and exists (select 1 from fleet.vehicle_devices d
                      join fleet.vehicles v on v.id = d.vehicle_id
                      where d.tenant_id = p_tenant and d.effective_from < b.bs
                        and (d.effective_to is null or d.effective_to > f.s0 - b.lookback)
                        and (d.vehicle_id = f.vehicle_id or d.imei = f.imei
                             or fleet.plate_norm(v.plate) = fleet.plate_norm(f.plate)));
end $$;
