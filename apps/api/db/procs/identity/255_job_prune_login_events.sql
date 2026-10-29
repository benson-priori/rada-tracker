-- identity.job_prune_login_events: delete login events older than p_keep.
-- Callers: rada_worker, daily (repeated while a call returns p_limit).
-- Parameters: p_keep (30 to 730 days, default 90 days); p_limit (1..100000 rows per call, default 10000).
-- Raises: RD400 window_invalid, limit_invalid.
-- Invariants: returns the number deleted. The floor keeps every window that reads the table: the staff lockout (15
-- minutes), the detector's longest look-back (30 days of a user's countries) and the first month of an
-- investigation. The ceiling bounds how long an IP address and user agent are kept. A keep outside the range is
-- refused, not clamped, so a mistyped setting stops the job where an operator sees it. Both bounds are in days,
-- since an interval compare counts a month as 30 days (`interval '2 years'` is 720). One call deletes at most
-- p_limit rows, so it is a short write: login_events_by_at finds them and the ids are deleted through the primary
-- key, so a call reads the page, not the table (`id in (select ...)` hash-joins over a scan of the whole table).
drop function if exists identity.job_prune_login_events(interval);
create or replace function identity.job_prune_login_events(p_keep interval default interval '90 days',
                                                           p_limit integer default 10000)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_n integer;
begin
    if p_keep is null or p_keep not between interval '30 days' and interval '730 days' then
        raise exception 'keep 30 to 730 days' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 100000 then
        raise exception 'the limit is 1..100000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    delete from identity.login_events e
    where e.id = any(array(select x.id from identity.login_events x
                           where x.at < now() - p_keep
                           limit p_limit));
    get diagnostics v_n = row_count;
    return v_n;
end $$;
