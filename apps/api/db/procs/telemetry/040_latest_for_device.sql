-- telemetry.latest_for_device: one device with its latest position, for a device detail view.
-- Callers: rada_api.
-- Parameters: p_actor, p_imei.
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied; RD400 imei_invalid; RD404 device_not_found.
-- Invariants: visibility and the RLS context come from telemetry.visible_device; a device without a position yet
-- returns the device columns with null position columns. The columns are selected one by one rather than as a
-- cast row, because "select (...)::latest_t into v_row" would assign the whole composite to the first field.
create or replace function telemetry.latest_for_device(p_actor uuid, p_imei text)
returns telemetry.latest_t
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_row telemetry.latest_t;
begin
    perform telemetry.visible_device(p_actor, p_imei);
    select d.imei, d.plate, d.tenant_id, l.time, l.received_at, l.lat, l.lon, l.alt, l.angle, l.sats, l.speed,
           l.ignition, l.io, d.online, d.quarantined
    into v_row
    from devices.devices d
    left join telemetry.latest l on l.imei = d.imei
    where d.imei = p_imei;
    return v_row;
end $$;
