-- fleet.staff_vehicles_matching: the vehicles of every fleet a checked filter reaches, in plate order, so the list
-- and its count cannot disagree (internal).
-- Callers: fleet.staff_vehicles_list and fleet.staff_vehicles_count, after identity.assert_staff and
-- fleet.staff_vehicle_filter_check.
-- Parameters: p_filter: status, q (any part of the plate or of the fleet's name, any case, spaces ignored);
-- p_limit and p_offset, null and 0 for every match. They are applied here, not by the caller: the pinned
-- search_path stops the planner inlining this function, so a limit outside it would read every vehicle on the
-- platform to show one page.
-- Raises: nothing of its own (core.search_term refuses a q over 60 characters).
-- Invariants: read-only, and deliberately not confined to one tenant - it is the office's list across fleets, so
-- the caller is the only gate. Plates are unique platform-wide, so plate order is total: no vehicle appears on two
-- pages of an unchanged list, and nothing time-based moves a row between pages. q is compared as literal text
-- (strpos, not like), so a % or _ in it matches only itself; the fleet's name is folded the same way the search
-- term is, so "sunrise sacco" finds "Sunrise Sacco".
create or replace function fleet.staff_vehicles_matching(p_filter jsonb, p_limit integer default null,
                                                         p_offset integer default 0)
returns setof fleet.vehicles
language sql stable
set search_path = pg_catalog
as $$
    with f as materialized (select core.search_term(p_filter ->> 'q', 60) as q)
    select v.*
    from fleet.vehicles v
    cross join f
    where (p_filter ->> 'status' is null or v.status = p_filter ->> 'status')
      and (f.q is null
           or strpos(replace(v.plate, ' ', ''), f.q) > 0
           or exists (select 1 from tenancy.tenants t
                      where t.id = v.tenant_id
                        and strpos(replace(upper(t.name), ' ', ''), f.q) > 0))
    order by v.plate
    limit p_limit offset p_offset
$$;
