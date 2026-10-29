-- fleet.learned_place_promote: the owner turns a learned place into a zone of the draft set.
-- Callers: rada_api.
-- Parameters: p_actor (unscoped member with zones_edit), p_tenant, p_place, p_radius_m (default 100).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, then feature_off;
-- RD404 place_not_found; RD400 name_invalid; then those of fleet.zone_upsert (RD400 zone_invalid for a name over
-- 60 characters or a radius outside 20..20000 m; RD409 zone_set_too_large).
-- Invariants: the zone is added through fleet.zone_upsert, so every zone rule and its audit apply once; it lands
-- in the draft and is not published. An unnamed place is refused (name it first). A promoted place whose zone
-- exists returns that zone and changes nothing; one whose zone was deleted from the draft gets a new one. A
-- dismissed place may be promoted. Audited with the zone.
create or replace function fleet.learned_place_promote(p_actor uuid, p_tenant uuid, p_place uuid,
                                                       p_radius_m integer default 100)
returns fleet.zone_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_p fleet.learned_places;
    v_z fleet.zone_t;
begin
    v_p := fleet.visible_learned_place(p_actor, p_tenant, p_place, 'zones_edit');
    if v_p.status = 'promoted' and v_p.zone_id is not null then
        select z.id, z.zone_set_id, z.name, z.lat, z.lon, z.radius_m, z.main into v_z
        from fleet.zones z where z.id = v_p.zone_id;
        return v_z;
    end if;
    if v_p.name is null then
        raise exception 'name the place before promoting it' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    v_z := fleet.zone_upsert(p_actor, p_tenant, null, v_p.name, v_p.lat, v_p.lon, p_radius_m, false);
    update fleet.learned_places p set status = 'promoted', zone_id = v_z.id where p.id = v_p.id;
    perform audit.record(p_actor, p_tenant, 'fleet.learned_place_promoted',
                         jsonb_build_object('place_id', v_p.id, 'zone_id', v_z.id, 'zone_set_id', v_z.zone_set_id));
    return v_z;
end $$;
