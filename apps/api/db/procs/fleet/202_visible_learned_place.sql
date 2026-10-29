-- fleet.visible_learned_place: lock a learned place the actor may change, after asserting the membership and
-- permission, and leave the tenant RLS context for the calling procedure.
-- Callers: procedures only (learned_place_rename, learned_place_dismiss, learned_place_promote).
-- Parameters: p_actor, p_tenant, p_place, p_perm (the permission the caller needs).
-- Raises: RD403 from tenancy.assert_member, then feature_off (the package lacks learned_places); RD404
-- place_not_found.
-- Invariants: a learned place is a fleet-wide fact, learned from every vehicle, so only an unscoped member sees it;
-- a scoped member, another tenant's place and no place get the same answer, so an id cannot be probed. The row is
-- locked for update, so two changes to one place take turns.
create or replace function fleet.visible_learned_place(p_actor uuid, p_tenant uuid, p_place uuid, p_perm text)
returns fleet.learned_places
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_m tenancy.membership_t;
    v_p fleet.learned_places;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, p_perm);
    perform billing.require_feature(p_tenant, 'learned_places');
    if v_m.vehicle_scope is null then
        select * into v_p from fleet.learned_places p where p.id = p_place and p.tenant_id = p_tenant for update;
    end if;
    if v_p.id is null then
        raise exception 'no such learned place' using errcode = 'RD404', hint = 'place_not_found';
    end if;
    return v_p;
end $$;
