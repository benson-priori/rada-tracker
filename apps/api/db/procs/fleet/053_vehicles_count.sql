-- fleet.vehicles_count: how many vehicles a filter reaches, so a screen can offer every page of the list.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_filter: the filter of fleet.vehicles_list; its limit and
-- offset are checked and then ignored, so one filter gives both the page and the total.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 filter_invalid.
-- Invariants: a scoped member counts only plates in their scope; RLS confines the read to the tenant either way.
create or replace function fleet.vehicles_count(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}'::jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_m tenancy.membership_t;
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    perform fleet.vehicle_filter_check(v_f);

    return (select count(*) from fleet.vehicles_matching(v_m, p_tenant, v_f));
end $$;
