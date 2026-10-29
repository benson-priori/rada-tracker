-- fleet.learned_place_rename: the owner names a learned place.
-- Callers: rada_api.
-- Parameters: p_actor (unscoped member with zones_edit), p_tenant, p_place, p_name.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, then feature_off;
-- RD404 place_not_found; RD400 name_invalid.
-- Invariants: the name is the owner's from then on (name_source owner), so the geocoder never replaces it. The
-- current name again changes nothing and is not audited; otherwise audited with the old and new names.
create or replace function fleet.learned_place_rename(p_actor uuid, p_tenant uuid, p_place uuid, p_name text)
returns fleet.learned_place_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_p fleet.learned_places;
    v_name text;
    v_old text;
begin
    v_p := fleet.visible_learned_place(p_actor, p_tenant, p_place, 'zones_edit');
    v_name := fleet.learned_place_name(p_name);
    if v_name is null then
        raise exception 'a place name is required' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    if v_p.name is distinct from v_name then
        v_old := v_p.name;
        update fleet.learned_places p set name = v_name, name_source = 'owner'
        where p.id = v_p.id
        returning * into v_p;
        perform audit.record(p_actor, p_tenant, 'fleet.learned_place_renamed',
                             jsonb_build_object('place_id', v_p.id, 'from', v_old, 'to', v_name));
    end if;
    return fleet.learned_place_row(v_p);
end $$;
