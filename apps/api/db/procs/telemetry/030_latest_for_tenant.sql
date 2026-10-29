-- telemetry.latest_for_tenant: every device of a tenant with its latest position, for the live map.
-- Callers: rada_api.
-- Parameters: p_actor (member with devices_view), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: membership verified inside; a vehicle-scoped member sees only plates in the scope; RLS on
-- devices.devices and telemetry.latest is active (tenant context from assert_member), so even a wrong join
-- could not leak another tenant's rows.
create or replace function telemetry.latest_for_tenant(p_actor uuid, p_tenant uuid)
returns setof telemetry.latest_t
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_m tenancy.membership_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'devices_view');
    return query
        select d.imei, d.plate, d.tenant_id, l.time, l.received_at, l.lat, l.lon, l.alt, l.angle, l.sats, l.speed,
               l.ignition, l.io, d.online, d.quarantined
        from devices.devices d
        left join telemetry.latest l on l.imei = d.imei and l.tenant_id = d.tenant_id
        where d.tenant_id = p_tenant
          and (v_m.vehicle_scope is null or d.plate = any(v_m.vehicle_scope))
        order by d.plate nulls last, d.imei;
end $$;
