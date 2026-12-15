-- fleet.zone_names_set: change what one published place is called and make it live at once, without the draft.
-- Callers: rada_api.
-- Parameters: p_actor (member with zones_edit), p_tenant, p_zone (a zone of a published set, as the person saw it),
-- p_name (the name every screen shows from now on), p_aliases (all its other names, at most 10; null is none).
-- Returns the zone as published.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied; RD400 name_invalid,
-- aliases_invalid; RD404 zone_not_found; RD409 zone_names_changed, zone_name_taken, and those of
-- fleet.zone_set_release.
-- Invariants:
--  1. Only the names change: the point, radius, main flag and kind stay. The new set is released as an owner's publish
--     is (fleet.zone_set_release), under the same lock, so it cannot cross a draft's publish or the worker's.
--  2. Zone ids change with every version, so p_zone may be of an older one: the zone that stands for it now is changed
--     (fleet.zone_route_end). When its names are no longer those of p_zone somebody else changed them first, and the
--     call is refused (zone_names_changed) rather than undoing that.
--  3. A zone that already has these names is returned as it is and nothing is published, so a phone that lost the
--     answer may send the same call again.
--  4. A name another place of the published set or the open draft goes by, as its name or an other name, is refused.
--  5. An automatic zone is recorded as edited by the owner, so the worker's next publish keeps the names.
--  6. A draft left open is not published. Its copy takes the names too, unless the draft already renamed it.
create or replace function fleet.zone_names_set(p_actor uuid, p_tenant uuid, p_zone uuid, p_name text,
                                                p_aliases text[])
returns fleet.zone_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_name text;
    v_aliases text[];
    v_prev uuid;
    v_draft uuid;
    v_copies uuid[];
    v_set uuid;
    v_seen fleet.zones;
    v_now fleet.zones;
    v_z fleet.zones;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    v_name := fleet.stage_text(p_name, 60, 'name_invalid');
    if v_name is null then
        raise exception 'a place needs a name' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    v_aliases := fleet.named_stage_aliases(v_name, p_aliases);
    perform pg_advisory_xact_lock(hashtextextended('fleet.zone_set:' || p_tenant::text, 0));
    select s.id into v_prev from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.status = 'published' order by s.version desc limit 1;
    select z.* into v_seen from fleet.zones z
    join fleet.zone_sets s on s.id = z.zone_set_id
    where z.id = p_zone and s.tenant_id = p_tenant and s.status = 'published';
    if found then
        select z.* into v_now from fleet.zones z
        where z.id = case when v_seen.zone_set_id = v_prev then v_seen.id else fleet.zone_route_end(v_prev, v_seen.id) end;
    end if;
    if v_now.id is null then
        raise exception 'no such published zone' using errcode = 'RD404', hint = 'zone_not_found';
    end if;
    if v_now.name = v_name and v_now.aliases = v_aliases then
        return fleet.zone_row(v_now);
    end if;
    if v_now.name <> v_seen.name or v_now.aliases <> v_seen.aliases then
        raise exception 'the names of this zone changed since it was shown'
            using errcode = 'RD409', hint = 'zone_names_changed';
    end if;

    select s.id into v_draft from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.status = 'draft' for update;
    v_copies := array(select d.id from fleet.zones d
                      where d.zone_set_id = v_draft and d.auto_key is not distinct from v_now.auto_key
                        and (v_now.auto_key is not null or lower(btrim(d.name)) = lower(btrim(v_now.name))
                             or (d.lat = v_now.lat and d.lon = v_now.lon)));
    perform fleet.zone_names_free(array[v_prev, v_draft], array_prepend(v_name, v_aliases),
                                  array_prepend(v_now.id, v_copies));

    insert into fleet.zone_sets(tenant_id, version, status, based_on, created_by, published_at)
    select p_tenant, coalesce(max(s.version), 0) + 1, 'published', v_prev, p_actor, now()
    from fleet.zone_sets s where s.tenant_id = p_tenant
    returning id into v_set;
    if v_now.auto_key is not null then
        insert into fleet.zone_overrides as o(tenant_id, auto_key, kind, name, aliases, lat, lon, radius_m, main,
                                              zone_set_id, decided_by)
        values (p_tenant, v_now.auto_key, 'edited', v_name, v_aliases, v_now.lat, v_now.lon, v_now.radius_m,
                v_now.main, v_set, p_actor)
        on conflict (tenant_id, auto_key) do update
            set kind = excluded.kind, name = excluded.name, aliases = excluded.aliases, lat = excluded.lat,
                lon = excluded.lon, radius_m = excluded.radius_m, main = excluded.main,
                zone_set_id = excluded.zone_set_id, decided_by = excluded.decided_by, decided_at = now();
    end if;
    insert into fleet.zones(tenant_id, zone_set_id, name, aliases, lat, lon, radius_m, main, kind)
    select p_tenant, v_set, case when z.id = v_now.id then v_name else z.name end,
           case when z.id = v_now.id then v_aliases else z.aliases end, z.lat, z.lon, z.radius_m, z.main, z.kind
    from fleet.zones z where z.zone_set_id = v_prev and z.auto_key is null;
    update fleet.zones d set name = v_name, aliases = v_aliases
    where d.id = any(v_copies) and lower(btrim(d.name)) = lower(btrim(v_now.name));
    perform fleet.zone_set_release(p_actor, p_tenant, v_set,
                                   jsonb_build_object('renamed', v_now.id, 'from', v_now.name, 'name', v_name,
                                                      'aliases', to_jsonb(v_aliases), 'draft_id', v_draft));
    select z.* into v_z from fleet.zones z where z.zone_set_id = v_set and z.name = v_name;
    return fleet.zone_row(v_z);
end $$;
