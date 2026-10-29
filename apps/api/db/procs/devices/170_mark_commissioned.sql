-- devices.mark_commissioned: record that a tracker passed commissioning (parity with the old allowed.commissioned_at
-- until install.job_activate exists in week 2).
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_edit), p_imei.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 device_unknown.
-- Invariants: audited; idempotent (the timestamp moves to now on repeat).
create or replace function devices.mark_commissioned(p_actor uuid, p_imei text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
begin
    perform identity.assert_staff(p_actor, 'inventory_edit');
    update devices.devices set commissioned_at = now(), updated_at = now() where imei = p_imei;
    if not found then
        raise exception 'device not in inventory' using errcode = 'RD404', hint = 'device_unknown';
    end if;
    perform audit.record(p_actor, null, 'devices.commissioned', jsonb_build_object('imei', p_imei));
end $$;
