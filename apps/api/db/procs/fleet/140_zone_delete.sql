-- fleet.zone_delete: remove a zone from the tenant's draft set.
-- Callers: rada_api.
-- Parameters: p_actor (member with zones_edit), p_tenant, p_zone.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD409 zone_set_published.
-- Invariants: false when the zone is not in the draft (already gone, or never there), so a retry is safe; a
-- zone of a published set is refused, because trips were computed against it.
create or replace function fleet.zone_delete(p_actor uuid, p_tenant uuid, p_zone uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_draft uuid;
    v_name text;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'zones_edit');
    select s.id into v_draft from fleet.zone_sets s where s.tenant_id = p_tenant and s.status = 'draft';
    if exists (select 1 from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
               where z.id = p_zone and s.status = 'published') then
        raise exception 'that zone belongs to a published set' using errcode = 'RD409', hint = 'zone_set_published';
    end if;
    delete from fleet.zones z where z.id = p_zone and z.zone_set_id = v_draft returning z.name into v_name;
    if v_name is null then
        return false;
    end if;
    perform audit.record(p_actor, p_tenant, 'fleet.zone_deleted',
                         jsonb_build_object('zone_set_id', v_draft, 'zone_id', p_zone, 'name', v_name));
    return true;
end $$;
