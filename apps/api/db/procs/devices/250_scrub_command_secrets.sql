-- devices.scrub_command_secrets: mask the access secrets in commands that left the queue before the trigger
-- devices.commands_mask existed (migration 0040), so no row stored earlier keeps them in clear.
-- Callers: post_migrate.sql, as rada_owner, on every apply. Not granted to any role.
-- Parameters: none.
-- Raises: nothing.
-- Invariants: returns the count changed, and a second call changes nothing. Queued commands are left as written,
-- because the listener has yet to send them.
create or replace function devices.scrub_command_secrets()
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_n integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    update devices.commands c
       set command = devices.mask_secrets(c.command), response = devices.mask_secrets(c.response)
     where c.status <> 'queued'
       and (c.command <> devices.mask_secrets(c.command) or c.response is distinct from devices.mask_secrets(c.response));
    get diagnostics v_n = row_count;
    perform set_config('app.bypass_rls', 'off', true);
    return v_n;
end $$;
