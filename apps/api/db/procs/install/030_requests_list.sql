-- install.requests_list: the install requests of one tenant, or of every tenant for staff.
-- Callers: rada_api.
-- Parameters: p_actor, p_tenant (null means every tenant, which needs staff customers_view), p_filter: status,
-- limit (1..500, default 100).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, not_staff;
-- RD400 filter_invalid.
-- Invariants: with a tenant the read goes through the tenant policy; without one it runs under bypass, which is
-- why that branch requires a staff permission.
create or replace function install.requests_list(p_actor uuid, p_tenant uuid default null,
                                                 p_filter jsonb default '{}'::jsonb)
returns setof install.request_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_status text;
    v_limit integer;
begin
    if p_tenant is null then
        perform identity.assert_staff(p_actor, 'customers_view');
    else
        perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    end if;
    if jsonb_typeof(v_f) <> 'object'
       or exists (select 1 from jsonb_object_keys(v_f) k where k not in ('status', 'limit'))
       or (v_f ? 'status' and jsonb_typeof(v_f -> 'status') <> 'string')
       or (v_f ? 'limit' and jsonb_typeof(v_f -> 'limit') <> 'number') then
        raise exception 'filter keys: status, limit' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    v_status := v_f ->> 'status';
    v_limit := greatest(1, least(coalesce((v_f ->> 'limit')::integer, 100), 500));
    return query
        select (install.request_row(r.id)).*
        from install.requests r
        where (p_tenant is null or r.tenant_id = p_tenant)
          and (v_status is null or r.status = v_status)
        order by r.created_at desc
        limit v_limit;
end $$;
