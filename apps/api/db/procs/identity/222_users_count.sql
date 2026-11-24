-- identity.users_count: how many users a filter reaches, so a screen can offer every page of the list.
-- Callers: rada_api.
-- Parameters: p_actor (customers_view), p_filter: the filter of identity.users_list; its limit and offset are checked
-- and then ignored, so one filter gives both the page and the total.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: every call that answers writes one users.counted audit row after the read, with the filters and the
-- total. A count answers the same question as the list ("is there a number like this?"), so a walk by count alone
-- leaves the same trace as a walk by list.
create or replace function identity.users_count(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_n bigint;
begin
    perform identity.assert_staff(p_actor, 'customers_view');
    perform identity.user_filter_check(v_f);
    v_n := (select count(*) from identity.users_matching(v_f));
    perform audit.record(p_actor, null, 'users.counted',
                         jsonb_build_object('kind', v_f ->> 'kind', 'status', v_f ->> 'status', 'q', v_f ->> 'q',
                                            'total', v_n));

    return v_n;
end $$;
