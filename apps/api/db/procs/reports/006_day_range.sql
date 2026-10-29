-- reports.day_range: the operating days a report covers, checked (internal).
-- Callers: the reports procedures, before they read anything.
-- Parameters: p_to (the last operating day; null is today, core.operating_day(now())), p_days (1 to 31, counting
-- p_to).
-- Raises: RD400 range_invalid (p_days null or outside 1 to 31, p_to after today, or p_to infinite).
-- Invariants: every report is bounded to 31 operating days ending no later than today (Q12, Q13), so no read
-- grows with a tenant's history. An infinite p_to is refused because generate_series over it never ends.
create or replace function reports.day_range(p_to date, p_days integer, out from_day date, out to_day date)
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_today date := core.operating_day(now());
begin
    to_day := coalesce(p_to, v_today);
    if p_days is null or p_days not between 1 and 31 or to_day > v_today or not isfinite(to_day) then
        raise exception 'a report covers 1 to 31 operating days ending no later than today'
            using errcode = 'RD400', hint = 'range_invalid';
    end if;
    from_day := to_day - (p_days - 1);
end $$;
