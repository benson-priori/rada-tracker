-- devices.mark_command_sent: queued -> sent.
-- Callers: rada_listener.
-- Parameters: p_id.
-- Raises: RD409 command_in_flight when another command for the same IMEI is already sent.
-- Invariants: the partial unique index commands_one_in_flight is the arbiter of "one in flight per IMEI";
-- returns false (no raise) when the command is not queued or does not exist.
create or replace function devices.mark_command_sent(p_id bigint)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    update devices.commands set status = 'sent', sent_at = now() where id = p_id and status = 'queued';
    return found;
exception when unique_violation then
    raise exception 'another command is in flight for this device' using errcode = 'RD409', hint = 'command_in_flight';
end $$;
