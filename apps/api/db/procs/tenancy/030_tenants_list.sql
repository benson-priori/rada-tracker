-- tenancy.tenants_list: staff listing of tenants with a small filter.
-- Callers: rada_api.
-- Parameters: p_actor (customers_view), p_filter: kind, status, q (name prefix, case-insensitive), limit (1..500).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: newest first.
create or replace function tenancy.tenants_list(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns setof tenancy.tenant_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_kind text;
    v_status text;
    v_q text;
    v_limit integer;
begin
    perform identity.assert_staff(p_actor, 'customers_view');
    if jsonb_typeof(coalesce(p_filter, '{}'::jsonb)) <> 'object'
       or exists (select 1 from jsonb_object_keys(coalesce(p_filter, '{}'::jsonb)) k
                  where k not in ('kind', 'status', 'q', 'limit')) then
        raise exception 'filter keys: kind, status, q, limit' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    begin
        v_kind := p_filter ->> 'kind';
        v_status := p_filter ->> 'status';
        v_q := p_filter ->> 'q';
        v_limit := coalesce((p_filter ->> 'limit')::integer, 100);
    exception when others then
        raise exception 'bad filter value' using errcode = 'RD400', hint = 'filter_invalid';
    end;
    if v_limit not between 1 and 500 or length(coalesce(v_q, '')) > 120 then
        raise exception 'limit 1..500 and q up to 120 chars' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    return query
        select (tenancy.tenant_row(t.id)).* from tenancy.tenants t
        where (v_kind is null or t.kind = v_kind)
          and (v_status is null or t.status = v_status)
          and (v_q is null or t.name ilike v_q || '%')
        order by t.created_at desc
        limit v_limit;
end $$;
