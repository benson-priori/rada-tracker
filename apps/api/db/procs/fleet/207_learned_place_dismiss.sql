-- fleet.learned_place_dismiss: the owner sets a learned place aside.
-- Callers: rada_api.
-- Parameters: p_actor (unscoped member with zones_edit), p_tenant, p_place.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, then feature_off;
-- RD404 place_not_found; RD409 place_promoted.
-- Invariants: a dismissed place is not listed by default and keeps counting visits. Dismissing it again changes
-- nothing. A promoted place whose zone exists is refused, because the zone is the owner's decision now; one whose
-- zone was deleted from the draft may be dismissed. Audited when it changes.
create or replace function fleet.learned_place_dismiss(p_actor uuid, p_tenant uuid, p_place uuid)
returns fleet.learned_place_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_p fleet.learned_places;
begin
    v_p := fleet.visible_learned_place(p_actor, p_tenant, p_place, 'zones_edit');
    if v_p.status = 'promoted' and v_p.zone_id is not null then
        raise exception 'that place is a zone now' using errcode = 'RD409', hint = 'place_promoted';
    end if;
    if v_p.status <> 'dismissed' then
        update fleet.learned_places p set status = 'dismissed' where p.id = v_p.id returning * into v_p;
        perform audit.record(p_actor, p_tenant, 'fleet.learned_place_dismissed', jsonb_build_object('place_id', v_p.id));
    end if;
    return fleet.learned_place_row(v_p);
end $$;
