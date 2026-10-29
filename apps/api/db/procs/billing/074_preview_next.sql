-- billing.preview_next: the lines each account would be issued at its next boundary, for boundaries in a range of
-- days, before the run issues them (3.1, 3.6): the runbook's check before a busy day, and the panel's view of an edit.
-- Callers: rada_api (staff with packages_view).
-- Parameters: p_actor, p_from and p_to (boundaries in [p_from, p_to), 1..31 days), p_after_boundary_on and
-- p_after_tenant (keyset: the last account of the page before, both or neither), p_limit (1..100 accounts).
-- Returns: every line of up to p_limit accounts that have lines, by boundary, then tenant, then billing.lines_for's
-- own order.
-- Raises: RD403 from identity.assert_staff; RD400 range_invalid, cursor_invalid, limit_invalid.
-- Invariants:
--  1. The lines are billing.lines_for's, the function the run issues from, so the preview and the invoice cannot
--     disagree on the same history.
--  2. An account counts toward p_limit only when it has lines, so a page is full exactly when it holds p_limit
--     accounts, and its last line names the next cursor. An account with none is passed over: not active at its
--     boundary, nothing linked, a free package, or an upgrade cut due at a mark. The period a cut opens shows once
--     the run has made the cut.
--  3. Accounts are read in the order of accounts_due ((coalesce(next_mark_on, next_starts_on), tenant_id)) and the
--     scan stops at the page's last account, so a page costs its accounts plus those passed over. A closed tenant's
--     skips have a boundary every day, so it sits in every range and costs one early return in lines_for each.
--  4. Writes nothing. Volatile like every read that sets the RLS context through identity.assert_staff.
create or replace function billing.preview_next(p_actor uuid, p_from date, p_to date,
                                                p_after_boundary_on date default null,
                                                p_after_tenant uuid default null, p_limit integer default 50)
returns setof billing.preview_line_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_acc record;
    v_taken integer := 0;
begin
    perform identity.assert_staff(p_actor, 'packages_view');
    if p_from is null or p_to is null or p_to <= p_from or p_to - p_from > 31 then
        raise exception 'a preview covers 1 to 31 days of boundaries' using errcode = 'RD400', hint = 'range_invalid';
    end if;
    if (p_after_boundary_on is null) <> (p_after_tenant is null) then
        raise exception 'a cursor is the last account''s boundary_on and tenant_id together'
            using errcode = 'RD400', hint = 'cursor_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 100 then
        raise exception 'the limit is 1..100' using errcode = 'RD400', hint = 'limit_invalid';
    end if;

    for v_acc in
        select a.tenant_id, coalesce(a.next_mark_on, a.next_starts_on) as boundary_on
        from billing.accounts a
        where coalesce(a.next_mark_on, a.next_starts_on) >= p_from
          and coalesce(a.next_mark_on, a.next_starts_on) < p_to
          and (p_after_boundary_on is null
               or (coalesce(a.next_mark_on, a.next_starts_on), a.tenant_id) > (p_after_boundary_on, p_after_tenant))
        order by coalesce(a.next_mark_on, a.next_starts_on), a.tenant_id
    loop
        return query select * from billing.lines_for(v_acc.tenant_id, v_acc.boundary_on);
        if found then
            v_taken := v_taken + 1;
            exit when v_taken >= p_limit;
        end if;
    end loop;
end $$;
