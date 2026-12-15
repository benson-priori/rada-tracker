-- fleet.zone_set_create: open the tenant's draft zone set, starting from whatever is published.
-- Callers: rada_api.
-- Parameters: p_actor (member with zones_edit), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: one draft per tenant (zone_sets_one_draft); a second call returns the existing draft rather than
-- failing, so the editor can be opened twice. A new draft copies the published zones, so editing starts from
-- what is live rather than from nothing, automatic zones included with their keys, and remembers the set it copied,
-- so the publish can tell which automatic zones the owner removed or changed. Audited.
create or replace function fleet.zone_set_create(p_actor uuid, p_tenant uuid)
returns fleet.zone_set_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_draft uuid;
    v_published uuid;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    select s.id into v_draft from fleet.zone_sets s where s.tenant_id = p_tenant and s.status = 'draft';
    if v_draft is null then
        select s.id into v_published from fleet.zone_sets s
        where s.tenant_id = p_tenant and s.status = 'published' order by s.version desc limit 1;
        insert into fleet.zone_sets(tenant_id, created_by, based_on) values (p_tenant, p_actor, v_published)
        returning id into v_draft;
        if v_published is not null then
            insert into fleet.zones(tenant_id, zone_set_id, name, aliases, lat, lon, radius_m, main, auto_key)
            select p_tenant, v_draft, z.name, z.aliases, z.lat, z.lon, z.radius_m, z.main, z.auto_key
            from fleet.zones z where z.zone_set_id = v_published;
        end if;
        perform audit.record(p_actor, p_tenant, 'fleet.zone_set_created',
                             jsonb_build_object('zone_set_id', v_draft, 'copied_from', v_published));
    end if;
    return fleet.zone_set_row(v_draft);
end $$;
