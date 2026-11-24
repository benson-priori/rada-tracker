-- identity.users_list: staff listing of users, one page at a time, with a small filter.
-- Callers: rada_api.
-- Parameters: p_actor (customers_view), p_filter: kind, status, q (any part of the phone, email or name, any case,
-- matched literally: % and _ match themselves), limit (1..500, default 100), offset (rows to skip, default 0).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: never a hash or secret; newest first. Every call that answers writes one users.listed audit row after
-- the read, with the filters and the row count, so a walk of phone numbers, by search or by page, leaves a trace a
-- super can read.
create or replace function identity.users_list(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns setof identity.user_t
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_limit integer;
    v_offset integer;
    v_n integer;
begin
    perform identity.assert_staff(p_actor, 'customers_view');
    perform identity.user_filter_check(v_f);
    v_limit := coalesce((v_f ->> 'limit')::integer, 100);
    v_offset := core.page_offset(v_f);
    return query
        select (identity.to_user_t(u)).*
        from identity.users_matching(v_f, v_limit, v_offset) u
        order by u.created_at desc, u.id;
    get diagnostics v_n = row_count;
    perform audit.record(p_actor, null, 'users.listed',
                         jsonb_build_object('kind', v_f ->> 'kind', 'status', v_f ->> 'status', 'q', v_f ->> 'q',
                                            'limit', v_limit, 'offset', v_offset, 'rows', v_n));
end $$;
