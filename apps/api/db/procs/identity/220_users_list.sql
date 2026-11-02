-- identity.users_list: staff listing of users with a small filter.
-- Callers: rada_api.
-- Parameters: p_actor (customers_view), p_filter: kind, status, q (prefix of phone, email or name, case-insensitive,
-- matched literally: %, _ and \ match themselves),
-- limit (1..500, default 100).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: never a hash or secret; newest first. q is escaped before it reaches LIKE, so a staff search cannot
-- widen into a wildcard listing. Every call that answers writes one users.listed audit row after the read, with the
-- filters and the row count, so a prefix-by-prefix walk of phone numbers leaves a trace a super can read.
create or replace function identity.users_list(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns setof identity.user_t
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_kind text;
    v_status text;
    v_q text;
    v_like text;
    v_limit integer;
    v_n integer;
begin
    perform identity.assert_staff(p_actor, 'customers_view');
    if jsonb_typeof(coalesce(p_filter, '{}'::jsonb)) <> 'object'
       or exists (select 1 from jsonb_object_keys(coalesce(p_filter, '{}'::jsonb)) k where k not in ('kind', 'status', 'q', 'limit')) then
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
    v_like := replace(replace(replace(v_q, '\', '\\'), '%', '\%'), '_', '\_') || '%';
    return query
        select (identity.to_user_t(u)).* from identity.users u
        where (v_kind is null or u.kind = v_kind)
          and (v_status is null or u.status = v_status)
          and (v_q is null or u.phone like v_like escape '\' or u.email like lower(v_like) escape '\'
               or u.name ilike v_like escape '\')
        order by u.created_at desc
        limit v_limit;
    get diagnostics v_n = row_count;
    perform audit.record(p_actor, null, 'users.listed',
                         jsonb_build_object('kind', v_kind, 'status', v_status, 'q', v_q, 'limit', v_limit,
                                            'rows', v_n));
end $$;
