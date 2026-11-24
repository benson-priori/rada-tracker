-- tenancy.tenant_filter_check: refuse a tenant filter with an unknown or mistyped key, before anything reads it.
-- Callers: tenancy.tenants_list and tenancy.tenants_count.
-- Parameters: p_filter: kind, status, q (up to 120 characters), limit (1..500), offset.
-- Raises: RD400 filter_invalid.
-- Invariants: pure; reads no table.
create or replace function tenancy.tenant_filter_check(p_filter jsonb)
returns void
language plpgsql immutable
security invoker set search_path = pg_catalog
as $$
begin
    if jsonb_typeof(p_filter) <> 'object'
       or exists (select 1 from jsonb_object_keys(p_filter) k
                  where k not in ('kind', 'status', 'q', 'limit', 'offset'))
       or (p_filter ? 'kind' and jsonb_typeof(p_filter -> 'kind') <> 'string')
       or (p_filter ? 'status' and jsonb_typeof(p_filter -> 'status') <> 'string')
       or (p_filter ? 'q' and (jsonb_typeof(p_filter -> 'q') <> 'string' or length(p_filter ->> 'q') > 120))
       or (p_filter ? 'limit' and (jsonb_typeof(p_filter -> 'limit') <> 'number'
                                   or (p_filter ->> 'limit') !~ '^[1-9][0-9]{0,2}$')) then
        raise exception 'unknown or mistyped filter key' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    if (p_filter ->> 'limit')::integer > 500 then
        raise exception 'limit is 1..500' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    perform core.page_offset(p_filter);
end $$;
