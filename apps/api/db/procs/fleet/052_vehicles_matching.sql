-- fleet.vehicles_matching: the vehicles a checked filter reaches, in plate order, so the list and its count cannot
-- disagree (internal).
-- Callers: fleet.vehicles_list and fleet.vehicles_count, after tenancy.assert_member and fleet.vehicle_filter_check.
-- Parameters: p_m (the membership from tenancy.assert_member), p_tenant, p_filter: status, q (any part of the plate,
-- any case, spaces ignored), with_device (bool); p_limit and p_offset, null and 0 for every match. They are applied
-- here, not by the caller: the pinned search_path stops the planner inlining this function, so a limit outside it
-- would read the whole tenant to show one page.
-- Raises: nothing.
-- Invariants: read-only. A scoped member matches only plates in their scope. q is compared as literal text, so a
-- % or _ in it matches only itself.
create or replace function fleet.vehicles_matching(p_m tenancy.membership_t, p_tenant uuid, p_filter jsonb,
                                                   p_limit integer default null, p_offset integer default 0)
returns setof fleet.vehicles
language sql stable
set search_path = pg_catalog
as $$
    with f as materialized (select replace(fleet.plate_norm(p_filter ->> 'q'), ' ', '') as q,
                                   (p_filter ->> 'with_device')::boolean as with_device)
    select v.*
    from fleet.vehicles v
    cross join f
    where v.tenant_id = p_tenant
      and (p_filter ->> 'status' is null or v.status = p_filter ->> 'status')
      and (f.q is null or strpos(replace(v.plate, ' ', ''), f.q) > 0)
      and ((p_m).vehicle_scope is null or v.plate = any((p_m).vehicle_scope))
      and (f.with_device is null
           or f.with_device = exists (select 1 from fleet.vehicle_devices d
                                      where d.vehicle_id = v.id and d.effective_to is null))
    order by v.plate
    limit p_limit offset p_offset
$$;
