-- fleet.latest_positions: the live map. One row per active vehicle of a tenant with the latest position of the
-- device currently on it.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view, a support grant included), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: the position is reached through the vehicle's open device link, so a device moved between vehicles
-- yesterday does not move yesterday's history and does not appear twice today. A vehicle with no device, or a
-- device that has never reported, comes back with null position columns rather than being left out, because the
-- map must show every vehicle. Four fields are computed here so that every client draws the same picture rather
-- than inventing its own threshold: online is the listener's view of the TCP session, from the device row;
-- stale is silence longer than fleet.stale_after for the model; moving reads the movement input (IO 240) when
-- the device sends one and falls back to 5 km/h, and is never true for a stale position, so parked GPS jitter
-- cannot make a marker flicker; quarantined marks a device that failed SIM attestation, so a client never draws
-- its position as truth. zone_name is the published zone the vehicle sits in, or null.
-- A scoped member sees only their plates. RLS on fleet.vehicles, fleet.vehicle_devices, telemetry.latest and
-- devices.devices is active inside the call.
create or replace function fleet.latest_positions(p_actor uuid, p_tenant uuid)
returns setof fleet.vehicle_position_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_m tenancy.membership_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    return query
        with rows as (
            select v.id as vehicle_id, v.plate, d.imei, l.time, l.received_at, l.lat, l.lon, l.angle, l.speed,
                   l.ignition, coalesce(dev.online, false) as online,
                   l.time is not null and l.time < now() - fleet.stale_after(dev.model) as stale,
                   coalesce(l.quarantined, false) as quarantined,
                   case when l.io ? '240' then (l.io ->> '240') = '1'
                        else coalesce(l.speed, 0) >= 5 end as moving_raw
            from fleet.vehicles v
            left join fleet.vehicle_devices d on d.vehicle_id = v.id and d.effective_to is null
            left join telemetry.latest l on l.imei = d.imei
            left join devices.devices dev on dev.imei = d.imei
            where v.tenant_id = p_tenant and v.status = 'active'
              and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
        )
        select r.vehicle_id, r.plate, r.imei, r.time, r.received_at, r.lat, r.lon, r.angle, r.speed, r.ignition,
               r.online, coalesce(r.stale, false), r.quarantined,
               r.time is not null and not coalesce(r.stale, false) and r.moving_raw,
               fleet.zone_at(p_tenant, r.lat, r.lon)
        from rows r
        order by r.plate;
end $$;
