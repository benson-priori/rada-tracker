-- fleet.zone_publish_one: name one area and make it live at once, without the draft.
-- Callers: rada_api.
-- Parameters: p_actor (member with zones_edit), p_tenant, p_name, p_lat, p_lon, p_radius_m, p_overnight (whether
-- vehicles park there for the night; null when the person does not know).
-- Returns the zone as published. It is main, so trips start and end there, unless vehicles sleep there: a trip must
-- never end as done where the vehicle parks for the night. Null p_overnight is answered by the tenant's night spots.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied; RD400 zone_invalid;
-- RD409 zone_name_taken, zone_set_too_large, main_zone_required.
-- Invariants:
--  1. The new set is the published set's manual zones and this one, filled and released as an owner's publish is
--     (fleet.zone_set_release), under the same lock, so it cannot cross a draft's publish or the worker's.
--  2. A draft left open is not published. It gains the zone too, so publishing it later does not take the area away.
--  3. An area already published with this name, point and radius is returned as it is and nothing is published, so a
--     phone that lost the answer may send it again.
--  4. A name another zone of the published set or the open draft goes by, as its name or an other name, is refused, in
--     any case. An automatic zone whose centre lies inside the area makes way for it, so its names are free.
create or replace function fleet.zone_publish_one(p_actor uuid, p_tenant uuid, p_name text, p_lat double precision,
                                                  p_lon double precision, p_radius_m integer,
                                                  p_overnight boolean default null)
returns fleet.zone_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_name text;
    v_main boolean;
    v_prev uuid;
    v_draft uuid;
    v_set uuid;
    v_z fleet.zones;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    v_name := fleet.zone_shape_check(p_name, p_lat, p_lon, p_radius_m);
    perform pg_advisory_xact_lock(hashtextextended('fleet.zone_set:' || p_tenant::text, 0));
    select s.id into v_prev from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.status = 'published' order by s.version desc limit 1;
    select * into v_z from fleet.zones z
    where z.zone_set_id = v_prev and z.auto_key is null and z.name = v_name and z.lat = p_lat and z.lon = p_lon
      and z.radius_m = p_radius_m
    limit 1;
    if found then
        return fleet.zone_row(v_z);
    end if;
    select s.id into v_draft from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.status = 'draft' for update;
    perform fleet.zone_names_free(array[v_prev, v_draft], array[v_name], array(
        select z.id from fleet.zones z
        where z.zone_set_id in (v_prev, v_draft) and z.auto_key is not null
          and fleet.distance_m(p_lat, p_lon, z.lat, z.lon) <= p_radius_m));
    if (select count(*) from fleet.zones z where z.zone_set_id = v_draft) >= 200
       or (select count(*) from fleet.zones z where z.zone_set_id = v_prev and z.auto_key is null) >= 200 then
        raise exception 'a zone set holds at most 200 zones' using errcode = 'RD409', hint = 'zone_set_too_large';
    end if;
    v_main := not coalesce(p_overnight, fleet.night_spot_meets(p_tenant, p_lat, p_lon, p_radius_m));

    insert into fleet.zone_sets(tenant_id, version, status, based_on, created_by, published_at)
    select p_tenant, coalesce(max(s.version), 0) + 1, 'published', v_prev, p_actor, now()
    from fleet.zone_sets s where s.tenant_id = p_tenant
    returning id into v_set;
    insert into fleet.zones(tenant_id, zone_set_id, name, aliases, lat, lon, radius_m, main, kind)
    select p_tenant, v_set, z.name, z.aliases, z.lat, z.lon, z.radius_m, z.main, z.kind
    from fleet.zones z where z.zone_set_id = v_prev and z.auto_key is null;
    insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m, main)
    values (p_tenant, v_set, v_name, p_lat, p_lon, p_radius_m, v_main)
    returning * into v_z;
    if v_draft is not null then
        insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m, main)
        values (p_tenant, v_draft, v_name, p_lat, p_lon, p_radius_m, v_main);
    end if;
    perform fleet.zone_set_release(p_actor, p_tenant, v_set,
                                   jsonb_build_object('added', v_z.id, 'name', v_name, 'main', v_main,
                                                      'draft_id', v_draft));
    return fleet.zone_row(v_z);
end $$;
