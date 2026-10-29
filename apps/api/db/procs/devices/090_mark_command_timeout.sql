-- devices.mark_command_timeout: sent -> timeout when no reply arrived in time.
-- Callers: rada_listener.
-- Parameters: p_id.
-- Raises: nothing.
-- Invariants: only a sent command can time out; returns false (no raise) otherwise, so a reply that raced the
-- timeout wins.
create or replace function devices.mark_command_timeout(p_id bigint)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    update devices.commands set status = 'timeout' where id = p_id and status = 'sent';
    return found;
end $$;
