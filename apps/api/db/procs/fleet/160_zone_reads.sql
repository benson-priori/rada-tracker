-- fleet.zone_set_current: the live geometry of a tenant, or its draft when asked for it.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_include_draft.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: a null composite when the tenant has never published (and has no draft, when asked for one).
create or replace function fleet.zone_set_current(p_actor uuid, p_tenant uuid, p_include_draft boolean default false)
returns fleet.zone_set_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_id uuid;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    if p_include_draft then
        select s.id into v_id from fleet.zone_sets s where s.tenant_id = p_tenant and s.status = 'draft';
    end if;
    if v_id is null then
        select s.id into v_id from fleet.zone_sets s
        where s.tenant_id = p_tenant and s.status = 'published' order by s.version desc limit 1;
    end if;
    return fleet.zone_set_row(v_id);
end $$;

-- fleet.zones_list: the zones of a set, main first then by name.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_zone_set (null means the current published set).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: RLS confines the read to the tenant, so a set id from another tenant returns nothing rather than
-- another tenant's geometry.
create or replace function fleet.zones_list(p_actor uuid, p_tenant uuid, p_zone_set uuid default null)
returns setof fleet.zone_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_id uuid := p_zone_set;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    if v_id is null then
        select s.id into v_id from fleet.zone_sets s
        where s.tenant_id = p_tenant and s.status = 'published' order by s.version desc limit 1;
    end if;
    return query
        select z.id, z.zone_set_id, z.name, z.lat, z.lon, z.radius_m, z.main, z.aliases
        from fleet.zones z
        where z.zone_set_id = v_id
        order by z.main desc, z.name;
end $$;
