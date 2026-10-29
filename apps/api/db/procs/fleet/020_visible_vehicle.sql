-- fleet.visible_vehicle: load a vehicle the actor may act on, after asserting the membership and permission, and
-- leave the tenant RLS context for the calling procedure.
-- Callers: procedures only (every vehicle-scoped procedure in this schema).
-- Parameters: p_actor, p_tenant, p_vehicle, p_perm (the permission the caller needs), p_lock (select for update).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 vehicle_not_found.
-- Invariants: the vehicle is read through the tenant policy, so another tenant's vehicle is invisible and
-- therefore vehicle_not_found rather than a permission error; a member with a vehicle_scope sees only plates in
-- that scope, with the same answer for anything outside it, so a plate cannot be probed.
create or replace function fleet.visible_vehicle(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_perm text,
                                                 p_lock boolean default false)
returns fleet.vehicles
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_m tenancy.membership_t;
    v_v fleet.vehicles;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, p_perm);
    if p_lock then
        select * into v_v from fleet.vehicles v where v.id = p_vehicle for update;
    else
        select * into v_v from fleet.vehicles v where v.id = p_vehicle;
    end if;
    if v_v.id is null
       or (v_m.vehicle_scope is not null and not (v_v.plate = any(v_m.vehicle_scope))) then
        raise exception 'no such vehicle' using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;
    return v_v;
end $$;
