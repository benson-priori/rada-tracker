-- tenancy.tenants_count: how many tenants a filter reaches, so a screen can offer every page of the list.
-- Callers: rada_api.
-- Parameters: p_actor (customers_view), p_filter: the filter of tenancy.tenants_list; its limit and offset are
-- checked and then ignored, so one filter gives both the page and the total.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: read-only.
create or replace function tenancy.tenants_count(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
begin
    perform identity.assert_staff(p_actor, 'customers_view');
    perform tenancy.tenant_filter_check(v_f);

    return (select count(*) from tenancy.tenants_matching(v_f));
end $$;
