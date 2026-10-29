-- devices.mark_command_answered: sent -> answered with the tracker's reply.
-- Callers: rada_listener.
-- Parameters: p_id, p_response (text up to 65536 chars; null is stored as empty).
-- Raises: RD400 response_too_long.
-- Invariants: only a sent command can be answered; returns false (no raise) otherwise.
create or replace function devices.mark_command_answered(p_id bigint, p_response text)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    if length(coalesce(p_response, '')) > 65536 then
        raise exception 'response longer than 65536 characters' using errcode = 'RD400', hint = 'response_too_long';
    end if;
    update devices.commands
       set status = 'answered', answered_at = now(), response = coalesce(p_response, '')
     where id = p_id and status = 'sent';
    return found;
end $$;
