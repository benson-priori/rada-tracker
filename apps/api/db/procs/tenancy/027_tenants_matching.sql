-- tenancy.tenants_matching: the tenants a checked filter reaches, newest first, so the list and its count cannot
-- disagree (internal).
-- Callers: tenancy.tenants_list and tenancy.tenants_count, after identity.assert_staff and
-- tenancy.tenant_filter_check.
-- Parameters: p_filter: kind, status, q (any part of the name, any case); p_limit and p_offset, null and 0 for every
-- match. They are applied here, not by the caller: the pinned search_path stops the planner inlining this function,
-- so a limit outside it would read every tenant to show one page.
-- Raises: nothing.
-- Invariants: read-only. q is compared as literal text, so a % or _ in it matches only itself. The id settles equal
-- creation times, so the order is total and no tenant appears on two pages of an unchanged list.
create or replace function tenancy.tenants_matching(p_filter jsonb, p_limit integer default null,
                                                    p_offset integer default 0)
returns setof tenancy.tenants
language sql stable
set search_path = pg_catalog
as $$
    select t.*
    from tenancy.tenants t
    where (p_filter ->> 'kind' is null or t.kind = p_filter ->> 'kind')
      and (p_filter ->> 'status' is null or t.status = p_filter ->> 'status')
      and (p_filter ->> 'q' is null or strpos(lower(t.name), lower(p_filter ->> 'q')) > 0)
    order by t.created_at desc, t.id
    limit p_limit offset p_offset
$$;
