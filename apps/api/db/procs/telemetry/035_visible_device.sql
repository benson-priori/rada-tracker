-- telemetry.visible_device: resolve an IMEI the actor is allowed to read and set the RLS context for the caller.
-- Callers: procedures only (latest_for_device, positions_for_device).
-- Parameters: p_actor, p_imei.
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied; RD400 imei_invalid; RD404 device_not_found.
-- Invariants: staff holding inventory_view read any device under bypass; a tenant actor reads a device of a
-- tenant they belong to, and a vehicle-scoped member only a plate in their scope. The staff permission is
-- inventory_view, the tenant permission devices_view; they are different names on purpose. Anything the actor
-- may not see is device_not_found, never a permission error, so IMEIs cannot be probed, but a member of the
-- tenant who lacks devices_view does get permission_denied. Returns the tenant of the device (null for stock).
create or replace function telemetry.visible_device(p_actor uuid, p_imei text)
returns uuid
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_kind text;
    v_tenant uuid;
    v_plate text;
    v_hint text;
    v_m tenancy.membership_t;
begin
    v_kind := identity.actor_kind(p_actor);
    if p_imei is null or p_imei !~ '^[0-9]{15}$' then
        raise exception 'imei must be 15 digits' using errcode = 'RD400', hint = 'imei_invalid';
    end if;
    if v_kind = 'staff' and identity.staff_has(p_actor, 'inventory_view') then
        perform identity.assert_staff(p_actor, 'inventory_view');
        select d.tenant_id into v_tenant from devices.devices d where d.imei = p_imei;
        if not found then
            raise exception 'unknown device' using errcode = 'RD404', hint = 'device_not_found';
        end if;
        return v_tenant;
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select d.tenant_id, d.plate into v_tenant, v_plate from devices.devices d where d.imei = p_imei;
    if v_tenant is null then
        raise exception 'unknown device' using errcode = 'RD404', hint = 'device_not_found';
    end if;
    begin
        v_m := tenancy.assert_member(p_actor, v_tenant, 'devices_view');
    exception when sqlstate 'RD403' then
        get stacked diagnostics v_hint = pg_exception_hint;
        if v_hint in ('not_a_member', 'tenant_inactive') then
            raise exception 'unknown device' using errcode = 'RD404', hint = 'device_not_found';
        end if;
        raise;
    end;
    if v_m.vehicle_scope is not null and (v_plate is null or not (v_plate = any(v_m.vehicle_scope))) then
        raise exception 'unknown device' using errcode = 'RD404', hint = 'device_not_found';
    end if;
    return v_tenant;
end $$;
