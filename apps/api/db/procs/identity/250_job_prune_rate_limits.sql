-- identity.job_prune_rate_limits: delete the abuse counters no live limit can read: rate-limit hits older than p_keep
-- and per-day budgets whose operating day ended before now() - p_keep.
-- Callers: rada_worker, daily (repeated while a call returns p_limit in either column).
-- Parameters: p_keep (1 to 30 days, default 1 day); p_limit (1..100000 rows of each kind per call, default 10000).
-- Returns how many hits and budget rows were deleted.
-- Raises: RD400 window_invalid, limit_invalid.
-- Invariants: identity.rate_limit_hit's window is at most a day (86400 s), so a hit older than p_keep counts in no
-- window and deleting it cannot reopen a limit. A keep under a day would reopen every daily limit (OTP sends, invite
-- sends), so it is refused, not clamped. A budget row is read only on its operating day (identity.budget_hit with
-- core.operating_day), so a row of a day before core.operating_day(now() - p_keep) is over. A row is named by its
-- ctid, which holds within the one statement (rate_limit_hits has no key), so a call reads the page through a TID
-- scan, not the table. One call deletes at most p_limit rows of each kind, so it is a short write.
drop function if exists identity.job_prune_rate_limits(interval);
create or replace function identity.job_prune_rate_limits(p_keep interval default interval '1 day',
                                                          p_limit integer default 10000)
returns table(hits integer, budgets integer)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    if p_keep is null or p_keep not between interval '1 day' and interval '30 days' then
        raise exception 'keep 1 to 30 days' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 100000 then
        raise exception 'the limit is 1..100000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    delete from identity.rate_limit_hits h
    where h.ctid = any(array(select x.ctid from identity.rate_limit_hits x
                             where x.at < now() - p_keep
                             limit p_limit));
    get diagnostics hits = row_count;
    delete from identity.budget_hits b
    where b.ctid = any(array(select x.ctid from identity.budget_hits x
                             where x.day < core.operating_day(now() - p_keep)
                             limit p_limit));
    get diagnostics budgets = row_count;
    return next;
end $$;
