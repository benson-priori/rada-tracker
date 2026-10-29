-- devices.session_ended: mark a tracker offline when its socket closes.
-- Callers: rada_listener.
-- Parameters: p_imei, p_peer (must still be the stored peer, so a newer session is never clobbered).
-- Raises: nothing.
-- Invariants: only the session that owns the device row can end it; its in-flight command times out with it;
-- emits device.offline. Machine path: no audit row.
create or replace function devices.session_ended(p_imei text, p_peer text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_tenant uuid;
begin
    perform set_config('app.bypass_rls', 'on', true);
    update devices.devices
       set online = false,
           status = case when status = 'online' then 'offline' else status end
     where imei = p_imei and peer = p_peer and online
    returning tenant_id into v_tenant;
    if not found then
        return;
    end if;
    update devices.commands set status = 'timeout' where imei = p_imei and status = 'sent';
    perform core.events_append('device:' || p_imei, 'device.offline',
        jsonb_build_object('imei', p_imei, 'tenant_id', v_tenant, 'peer', p_peer));
end $$;
