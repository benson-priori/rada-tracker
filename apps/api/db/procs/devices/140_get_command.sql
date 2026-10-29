-- devices.get_command: one command with its state and response.
-- Callers: rada_api.
-- Parameters: p_actor, p_id.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 command_not_found; RD403 permission_denied.
-- Invariants: visibility rule of devices.visible_command with inventory_view for staff and devices_view for members.
create or replace function devices.get_command(p_actor uuid, p_id bigint)
returns devices.command_t
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
begin
    return devices.to_command_t(devices.visible_command(p_actor, p_id, 'devices_view', 'inventory_view', false));
end $$;
