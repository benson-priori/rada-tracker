-- devices.list_commands: recent commands across inventory, newest first.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_view), p_imei (null = all devices), p_limit (clamped to 1..500).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied.
-- Invariants: staff only; tenant members use get_command for their own commands.
create or replace function devices.list_commands(p_actor uuid, p_imei text, p_limit integer default 20)
returns setof devices.command_t
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
begin
    perform identity.assert_staff(p_actor, 'inventory_view');
    return query
        select (devices.to_command_t(c)).*
        from devices.commands c
        where p_imei is null or c.imei = p_imei
        order by c.id desc
        limit greatest(1, least(coalesce(p_limit, 20), 500));
end $$;
