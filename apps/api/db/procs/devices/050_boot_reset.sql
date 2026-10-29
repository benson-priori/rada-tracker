-- devices.boot_reset: forget every live session when the listener process starts.
-- Callers: rada_listener, once at start.
-- Parameters: none.
-- Raises: nothing.
-- Invariants: after a restart no device is online and no command is in flight; the counts are audited
-- (actor null) because a restart is an operational event worth a trail.
create or replace function devices.boot_reset()
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_devices integer;
    v_commands integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    with u as (
        update devices.devices
           set online = false, peer = null,
               status = case when status = 'online' then 'offline' else status end
         where online
        returning 1
    )
    select count(*) into v_devices from u;
    with u as (
        update devices.commands set status = 'timeout' where status = 'sent' returning 1
    )
    select count(*) into v_commands from u;
    perform audit.record(null, null, 'devices.boot_reset',
        jsonb_build_object('devices_offlined', v_devices, 'commands_timed_out', v_commands));
end $$;
