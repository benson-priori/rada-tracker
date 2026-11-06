-- devices.list_devices: one page of the tracker inventory, in IMEI order.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_view), p_filter jsonb object with optional keys status (text),
-- tenant_id (uuid), online (boolean), imei (prefix), plate (prefix, case-insensitive), q (any part of the IMEI or
-- plate), after_imei (0..15 digits, '' for the first page), limit (held to 1..1000, default 200), offset.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: unknown filter keys are refused rather than ignored. One order for every walk, by offset or after_imei,
-- so neither skips nor repeats a tracker heard between pages.
create or replace function devices.list_devices(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns setof devices.device_t
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_limit integer;
begin
    perform identity.assert_staff(p_actor, 'inventory_view');
    perform devices.device_filter_check(v_f);
    v_limit := greatest(1, least(coalesce((v_f ->> 'limit')::integer, 200), 1000));

    return query
        select (devices.to_device_t(d)).*
        from devices.devices_matching(v_f, v_limit, core.page_offset(v_f)) d
        order by d.imei;
end $$;
