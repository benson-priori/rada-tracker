-- devices.session_started: accept or refuse a tracker that completed the IMEI handshake.
-- Callers: rada_listener.
-- Parameters: p_imei (as received), p_peer (ip:port).
-- Raises: nothing for tracker input.
-- Invariants: only inventory IMEIs that are not retired are accepted; a refusal is always counted; an
-- offline-to-online transition emits device.online; a second live session from another peer emits
-- device.duplicate_session but is accepted (the listener closes the older socket). Machine path: no audit row.
create or replace function devices.session_started(p_imei text, p_peer text)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_dev devices.devices%rowtype;
begin
    perform set_config('app.bypass_rls', 'on', true);
    select * into v_dev from devices.devices where imei = p_imei for update;
    if not found or v_dev.status = 'retired' then
        perform devices.note_rejected(p_imei, p_peer);
        return false;
    end if;
    if v_dev.online and v_dev.peer is distinct from p_peer then
        perform core.events_append('device:' || p_imei, 'device.duplicate_session',
            jsonb_build_object('imei', p_imei, 'tenant_id', v_dev.tenant_id, 'old_peer', v_dev.peer, 'new_peer', p_peer));
    end if;
    if not v_dev.online then
        perform core.events_append('device:' || p_imei, 'device.online',
            jsonb_build_object('imei', p_imei, 'tenant_id', v_dev.tenant_id, 'peer', p_peer));
    end if;
    update devices.devices
       set online = true,
           peer = left(p_peer, 64),
           last_seen = now(),
           first_seen = coalesce(first_seen, now()),
           status = case when status in ('assigned', 'offline') then 'online' else status end
     where imei = p_imei;
    return true;
end $$;
