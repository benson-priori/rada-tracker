-- reports.day_range: the operating days a report covers, checked (internal).
-- Callers: the reports procedures, before they read anything.
-- Parameters: p_to (the last operating day; null is today, core.operating_day(now())), p_days (1 to 3660,
-- counting p_to).
-- Raises: RD400 range_invalid (p_days null or outside 1 to 3660, p_to after today, or p_to infinite).
-- Invariants: a report may go back over the fleet's whole history and never past today. The ten-year ceiling only
-- keeps the day series finite, as does refusing an infinite p_to; what bounds a long read is one row per day for the
-- fleet, and reports.vehicle_days' ceiling on the rows of a page.
create or replace function reports.day_range(p_to date, p_days integer, out from_day date, out to_day date)
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_today date := core.operating_day(now());
begin
    to_day := coalesce(p_to, v_today);
    if p_days is null or p_days not between 1 and 3660 or to_day > v_today or not isfinite(to_day) then
        raise exception 'a report covers 1 to 3660 operating days ending no later than today'
            using errcode = 'RD400', hint = 'range_invalid';
    end if;
    from_day := to_day - (p_days - 1);
end $$;
