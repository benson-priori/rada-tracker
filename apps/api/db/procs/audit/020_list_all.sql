-- audit.list_all: the whole audit log for Rada staff, newest first, one page at a time.
-- Callers: rada_api (`GET /staff/audit`).
-- Parameters: p_actor (staff whose role holds audit_view_all), p_tenant (one tenant, or null for every tenant and
-- the platform's own rows), p_who (one actor, or null), p_what (null; an exact action such as 'payments.assigned';
-- or a prefix ending in a dot such as 'payments.'), p_before (the id of the last row of the previous page, or
-- null for the first), p_limit (1..500).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid (a what that is
-- empty, over 64 chars or outside [a-z0-9_.], or a limit outside 1..500).
-- Invariants: the action is matched by equality, or by left(what, n) = prefix when it ends in a dot, never by LIKE,
-- so no pattern character in a filter widens it. The page is cut by id in the database, so its cost follows the
-- page. Every call that answers writes one audit.viewed row naming its filters and how many rows it returned, after
-- the read, so a page never contains its own trace and the next read shows it. The row carries p_tenant, so a
-- fleet's own audit view shows that Rada staff read its log.
create or replace function audit.list_all(p_actor uuid, p_tenant uuid, p_who uuid, p_what text, p_before bigint,
                                          p_limit integer)
returns table(id bigint, at timestamptz, actor uuid, tenant uuid, what text, meta jsonb)
language plpgsql volatile
security definer set search_path = pg_catalog, audit
as $$
declare
    v_n integer;
begin
    perform identity.assert_staff(p_actor, 'audit_view_all');
    if p_what is not null and p_what !~ '^[a-z0-9_.]{1,64}$' then
        raise exception 'what is 1..64 of [a-z0-9_.]' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 500 then
        raise exception 'limit is 1 to 500' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    return query
        select l.id, l.at, l.actor, l.tenant, l.what, l.meta
        from audit.log l
        where (p_tenant is null or l.tenant = p_tenant)
          and (p_who is null or l.actor = p_who)
          and (p_what is null
               or (right(p_what, 1) <> '.' and l.what = p_what)
               or (right(p_what, 1) = '.' and left(l.what, length(p_what)) = p_what))
          and (p_before is null or l.id < p_before)
        order by l.id desc
        limit p_limit;
    get diagnostics v_n = row_count;
    perform audit.record(p_actor, p_tenant, 'audit.viewed',
                         jsonb_build_object('tenant', p_tenant, 'who', p_who, 'what', p_what, 'before', p_before,
                                            'limit', p_limit, 'rows', v_n));
end $$;
