-- identity.users_matching: the users a checked filter reaches, newest first, so the list and its count cannot
-- disagree (internal).
-- Callers: identity.users_list and identity.users_count, after identity.assert_staff and
-- identity.user_filter_check.
-- Parameters: p_filter: kind, status, q (any part of the phone, email or name, any case); p_limit and p_offset, null
-- and 0 for every match. They are applied here, not by the caller: the pinned search_path stops the planner inlining
-- this function, so a limit outside it would read every user to show one page.
-- Raises: nothing.
-- Invariants: read-only. q is compared as literal text, so a % or _ in it matches only itself and a staff search
-- cannot widen into a wildcard listing. The id settles equal creation times, so the order is total and no user
-- appears on two pages of an unchanged list.
create or replace function identity.users_matching(p_filter jsonb, p_limit integer default null,
                                                    p_offset integer default 0)
returns setof identity.users
language sql stable
set search_path = pg_catalog
as $$
    select u.*
    from identity.users u
    where (p_filter ->> 'kind' is null or u.kind = p_filter ->> 'kind')
      and (p_filter ->> 'status' is null or u.status = p_filter ->> 'status')
      and (p_filter ->> 'q' is null
           or strpos(u.phone, p_filter ->> 'q') > 0
           or strpos(u.email, lower(p_filter ->> 'q')) > 0
           or strpos(lower(u.name), lower(p_filter ->> 'q')) > 0)
    order by u.created_at desc, u.id
    limit p_limit offset p_offset
$$;
