-- tenancy.tenants_list: staff listing of tenants, one page at a time, with a small filter.
-- Callers: rada_api.
-- Parameters: p_actor (customers_view), p_filter: kind, status, q (any part of the name, any case), limit (1..500,
-- default 100), offset (rows to skip, default 0).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: newest first.
create or replace function tenancy.tenants_list(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns setof tenancy.tenant_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
begin
    perform identity.assert_staff(p_actor, 'customers_view');
    perform tenancy.tenant_filter_check(v_f);
    return query
        select (tenancy.tenant_row(t.id)).*
        from tenancy.tenants_matching(v_f, coalesce((v_f ->> 'limit')::integer, 100), core.page_offset(v_f)) t
        order by t.created_at desc, t.id;
end $$;
