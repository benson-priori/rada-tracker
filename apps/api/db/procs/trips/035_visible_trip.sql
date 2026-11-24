-- trips.visible_trip: require that the actor may see one trip, after asserting the membership and fleet_view, and
-- leave the tenant RLS context for the calling procedure.
-- Callers: procedures only (trip_get, trip_checkpoints_get).
-- Parameters: p_actor, p_tenant, p_trip.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 trip_not_found.
-- Invariants: an unknown trip, one of another tenant and one on a vehicle outside the actor's scope are the same
-- answer, so a trip id cannot be probed. Returns the membership, for the caller's money gate.
create or replace function trips.visible_trip(p_actor uuid, p_tenant uuid, p_trip uuid)
returns tenancy.membership_t
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
    v_plate text;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    select v.plate into v_plate
    from trips.trips t join fleet.vehicles v on v.id = t.vehicle_id
    where t.id = p_trip and t.tenant_id = p_tenant;
    if v_plate is null or (v_m.vehicle_scope is not null and not (v_plate = any(v_m.vehicle_scope))) then
        raise exception 'no such trip' using errcode = 'RD404', hint = 'trip_not_found';
    end if;
    return v_m;
end $$;
