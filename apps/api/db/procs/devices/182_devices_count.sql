-- devices.devices_count: how many trackers a filter reaches, so a screen can offer every page of the list.
-- Callers: rada_api.
-- Parameters: p_actor (inventory_view), p_filter: the filter of devices.list_devices; its limit and offset are checked
-- and then ignored, so one filter gives both the page and the total.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: read-only.
create or replace function devices.devices_count(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
begin
    perform identity.assert_staff(p_actor, 'inventory_view');
    perform devices.device_filter_check(v_f);

    return (select count(*) from devices.devices_matching(v_f));
end $$;
