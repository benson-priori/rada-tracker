-- devices.devices_matching: the trackers a checked filter reaches, in IMEI order, so the list and its count cannot
-- disagree (internal).
-- Callers: devices.list_devices and devices.devices_count, after identity.assert_staff and
-- devices.device_filter_check.
-- Parameters: p_filter: status, tenant_id, online, imei (prefix), plate (prefix, any case), q (any part of the IMEI or
-- plate, any case, spaces ignored), after_imei; p_limit and p_offset, null and 0 for every match. They are applied
-- here, not by the caller: the pinned search_path stops the planner inlining this function, so a limit outside it
-- would read every tracker to show one page.
-- Raises: nothing.
-- Invariants: read-only. IMEI is the one order that holds still: last_seen moves with every message, so pages in that
-- order would skip and repeat trackers. imei, plate and q are compared as literal text, so a % or _ in them matches
-- only itself.
create or replace function devices.devices_matching(p_filter jsonb, p_limit integer default null,
                                                    p_offset integer default 0)
returns setof devices.devices
language sql stable
set search_path = pg_catalog
as $$
    with f as materialized (select core.search_term(p_filter ->> 'q') as q,
                                   upper(p_filter ->> 'plate') as plate)
    select d.*
    from devices.devices d
    cross join f
    where (p_filter ->> 'status' is null or d.status = p_filter ->> 'status')
      and (p_filter ->> 'tenant_id' is null or d.tenant_id = (p_filter ->> 'tenant_id')::uuid)
      and (p_filter ->> 'online' is null or d.online = (p_filter ->> 'online')::boolean)
      and (p_filter ->> 'imei' is null or starts_with(d.imei, p_filter ->> 'imei'))
      and (f.plate is null or starts_with(d.plate, f.plate))
      and (f.q is null or strpos(d.imei, f.q) > 0 or strpos(replace(d.plate, ' ', ''), f.q) > 0)
      and (p_filter ->> 'after_imei' is null or d.imei > p_filter ->> 'after_imei')
    order by d.imei
    limit p_limit offset p_offset
$$;
