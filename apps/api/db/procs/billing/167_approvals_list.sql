-- billing.approvals_list: staff movements in one state, oldest first, a page at a time.
-- Callers: rada_api (staff holding an action's permission).
-- Parameters: p_actor, p_state (pending, applied, rejected, stale or withdrawn), p_after_requested_at and p_after_id
-- (keyset: the last row of the page before, or null for the first page), p_limit (1..100).
-- Raises: RD403 from billing.approver_actions; RD400 filter_invalid (an unknown state), limit_invalid.
-- Invariants: read-only, paged in the database on approvals_by_state (state, requested_at, id). Only the actions whose
-- permission the actor holds are listed (billing.approver_actions), so a lowering of a rule reaches every
-- platform_settings holder (5.7). A movement applied at once is listed under applied, with needed 0.
create or replace function billing.approvals_list(p_actor uuid, p_state text default 'pending',
                                                  p_after_requested_at timestamptz default null,
                                                  p_after_id uuid default null, p_limit integer default 50)
returns setof billing.approval_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_actions text[];
begin
    v_actions := billing.approver_actions(p_actor);
    if p_state is null or p_state not in ('pending', 'applied', 'rejected', 'stale', 'withdrawn') then
        raise exception 'unknown state' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 100 then
        raise exception 'the limit is 1..100' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    return query
    select x.*
    from (select a.id, a.requested_at from billing.approvals a
          where a.state = p_state and a.action = any(v_actions)
            and (p_after_requested_at is null
                 or (a.requested_at, a.id)
                    > (p_after_requested_at, coalesce(p_after_id, '00000000-0000-0000-0000-000000000000'::uuid)))
          order by a.requested_at, a.id
          limit p_limit) h
    cross join lateral billing.approval_row(h.id) x
    order by h.requested_at, h.id;
end $$;
