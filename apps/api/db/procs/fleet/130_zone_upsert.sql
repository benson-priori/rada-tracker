-- fleet.zone_upsert: add or change a zone in the tenant's draft set.
-- Callers: rada_api.
-- Parameters: p_actor (member with zones_edit), p_tenant, p_zone (null inserts), p_name, p_lat, p_lon,
-- p_radius_m, p_main.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 zone_invalid; RD404 zone_not_found; RD409 zone_set_published, zone_set_too_large.
-- Invariants: only the draft is editable, because a published set is the geometry trips were computed under.
-- The draft is created when absent, so the first zone needs no separate call. A set has at most one main zone:
-- setting main here clears the flag on the others in the same statement sequence, which the partial unique index
-- then confirms.
create or replace function fleet.zone_upsert(p_actor uuid, p_tenant uuid, p_zone uuid, p_name text,
                                             p_lat double precision, p_lon double precision, p_radius_m integer,
                                             p_main boolean default false)
returns fleet.zone_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_draft uuid;
    v_z fleet.zones;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    if p_name is null or length(btrim(p_name)) not between 1 and 60
       or p_lat is null or p_lat not between -90 and 90
       or p_lon is null or p_lon not between -180 and 180
       or p_radius_m is null or p_radius_m not between 20 and 20000 then
        raise exception 'a zone is a name, a point and a radius of 20..20000 m'
            using errcode = 'RD400', hint = 'zone_invalid';
    end if;
    select s.id into v_draft from fleet.zone_sets s where s.tenant_id = p_tenant and s.status = 'draft' for update;
    if v_draft is null then
        v_draft := (fleet.zone_set_create(p_actor, p_tenant)).id;
    end if;
    if p_zone is not null and not exists (select 1 from fleet.zones z where z.id = p_zone and z.zone_set_id = v_draft) then
        if exists (select 1 from fleet.zones z where z.id = p_zone) then
            raise exception 'that zone belongs to a published set' using errcode = 'RD409', hint = 'zone_set_published';
        end if;
        raise exception 'no such zone in the draft' using errcode = 'RD404', hint = 'zone_not_found';
    end if;
    if p_zone is null and (select count(*) from fleet.zones z where z.zone_set_id = v_draft) >= 200 then
        raise exception 'a zone set holds at most 200 zones' using errcode = 'RD409', hint = 'zone_set_too_large';
    end if;
    if p_main then
        update fleet.zones z set main = false where z.zone_set_id = v_draft and z.main and z.id is distinct from p_zone;
    end if;
    if p_zone is null then
        insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m, main)
        values (p_tenant, v_draft, btrim(p_name), p_lat, p_lon, p_radius_m, coalesce(p_main, false))
        returning * into v_z;
    else
        update fleet.zones z
        set name = btrim(p_name), lat = p_lat, lon = p_lon, radius_m = p_radius_m,
            main = case when p_main then true else z.main end
        where z.id = p_zone
        returning * into v_z;
    end if;
    perform audit.record(p_actor, p_tenant, 'fleet.zone_upserted',
                         jsonb_build_object('zone_set_id', v_draft, 'zone_id', v_z.id, 'name', v_z.name,
                                            'main', v_z.main));
    return (v_z.id, v_z.zone_set_id, v_z.name, v_z.lat, v_z.lon, v_z.radius_m, v_z.main)::fleet.zone_t;
end $$;
