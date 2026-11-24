-- devices.assign_to_fleet: staff put a tracker from stock into a fleet, so its owner can link it to a vehicle.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_edit), p_imei, p_tenant (an active fleet).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied, tenant_inactive;
-- RD404 tenant_not_found, device_unknown; RD409 device_not_in_stock.
-- Invariants: only a stock unit with no fleet moves, so a tracker is never taken from one fleet into another. It
-- allocates as install.job_activate does: online or assigned by the unit's own online flag, and its latest
-- position joins the fleet when none held it, so a position seen before the allocation shows on the map. The
-- fleet row is share-locked so a suspension cannot land halfway. Audited as devices.device_allocated.
create or replace function devices.assign_to_fleet(p_actor uuid, p_imei text, p_tenant uuid)
returns devices.device_t
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_fleet text;
    v_dev devices.devices%rowtype;
    v_out devices.device_t;
begin
    perform identity.assert_staff(p_actor, 'inventory_edit');
    select t.status into v_fleet from tenancy.tenants t where t.id = p_tenant for share;
    if not found then
        raise exception 'unknown fleet' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    if v_fleet <> 'active' then
        raise exception 'the fleet is %', v_fleet using errcode = 'RD403', hint = 'tenant_inactive';
    end if;
    select * into v_dev from devices.devices d where d.imei = p_imei for update;
    if not found then
        raise exception 'device not in inventory' using errcode = 'RD404', hint = 'device_unknown';
    end if;
    if v_dev.status <> 'stock' or v_dev.tenant_id is not null then
        raise exception 'device is % and not free in stock', v_dev.status
            using errcode = 'RD409', hint = 'device_not_in_stock';
    end if;
    update devices.devices d
    set tenant_id = p_tenant, status = case when d.online then 'online' else 'assigned' end, updated_at = now()
    where d.imei = p_imei;
    update telemetry.latest l set tenant_id = p_tenant where l.imei = p_imei and l.tenant_id is null;
    perform audit.record(p_actor, p_tenant, 'devices.device_allocated',
                         jsonb_build_object('imei', p_imei, 'from', 'stock', 'by', 'staff'));
    select (devices.to_device_t(d)).* into v_out from devices.devices d where d.imei = p_imei;
    return v_out;
end $$;
