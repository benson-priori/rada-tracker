-- devices.next_queued_command: the next command to send to a connected tracker.
-- Callers: rada_listener.
-- Parameters: p_imei.
-- Raises: nothing.
-- Invariants: at most one command per IMEI is in flight (state sent), so nothing is returned while one is;
-- otherwise the oldest queued command. Uses index commands_queue (imei, status, id).
create or replace function devices.next_queued_command(p_imei text)
returns table(id bigint, command text)
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select c.id, c.command
        from devices.commands c
        where c.imei = p_imei and c.status = 'queued'
          and not exists (select 1 from devices.commands s where s.imei = p_imei and s.status = 'sent')
        order by c.id
        limit 1;
end $$;
