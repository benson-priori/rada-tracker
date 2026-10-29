-- fleet.learned_places_list: the tenant's learned places, most visited first, for the owner to name, dismiss or
-- promote.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_filter: status (candidate, dismissed or promoted;
-- default candidate), kind (turn or stop), min_visits (a whole number from 1; default 3), limit (1..500; default 100).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, then feature_off
-- (the package lacks learned_places); RD400 filter_invalid.
-- Invariants: a scoped member gets no rows, not an error, because a place learned from every vehicle would tell
-- them where vehicles outside their scope go. The page is cut in the index (learned_places_list) before each row
-- is projected, so the per-row reads (visits_7d, inside_zone) run for the page only.
create or replace function fleet.learned_places_list(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}'::jsonb)
returns setof fleet.learned_place_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_m tenancy.membership_t;
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_status text;
    v_kind text;
    v_min integer;
    v_limit integer;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    perform billing.require_feature(p_tenant, 'learned_places');
    if jsonb_typeof(v_f) <> 'object'
       or exists (select 1 from jsonb_object_keys(v_f) k where k not in ('status', 'kind', 'min_visits', 'limit'))
       or (v_f ? 'status' and (jsonb_typeof(v_f -> 'status') <> 'string'
                               or v_f ->> 'status' not in ('candidate', 'dismissed', 'promoted')))
       or (v_f ? 'kind' and (jsonb_typeof(v_f -> 'kind') <> 'string' or v_f ->> 'kind' not in ('turn', 'stop')))
       or (v_f ? 'min_visits' and (jsonb_typeof(v_f -> 'min_visits') <> 'number'
                                   or v_f ->> 'min_visits' !~ '^[1-9][0-9]{0,5}$'))
       or (v_f ? 'limit' and (jsonb_typeof(v_f -> 'limit') <> 'number'
                              or v_f ->> 'limit' !~ '^([1-9][0-9]?|[1-4][0-9]{2}|500)$')) then
        raise exception 'unknown or mistyped filter key' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    v_status := coalesce(v_f ->> 'status', 'candidate');
    v_kind := v_f ->> 'kind';
    v_min := coalesce((v_f ->> 'min_visits')::integer, 3);
    v_limit := coalesce((v_f ->> 'limit')::integer, 100);
    if v_m.vehicle_scope is not null then
        return;
    end if;
    return query
        with page as (
            select p, p.visits, p.last_seen
            from fleet.learned_places p
            where p.tenant_id = p_tenant and p.status = v_status and (v_kind is null or p.kind = v_kind)
              and p.visits >= v_min
            order by p.visits desc, p.last_seen desc
            limit v_limit
        )
        select r.*
        from page
        cross join lateral fleet.learned_place_row(page.p) r
        order by page.visits desc, page.last_seen desc;
end $$;
