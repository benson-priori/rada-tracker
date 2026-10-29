-- core.operating_day: the Nairobi operating day that a timestamp belongs to.
-- The day runs from 03:00 to 03:00 Africa/Nairobi, so 2026-10-15 02:30 EAT belongs to 2026-10-14.
-- Callers: every module that groups by day. STABLE, no table access.
create or replace function core.operating_day(p_at timestamptz) returns date
language sql stable strict parallel safe
set search_path = pg_catalog
as $$
    select ((p_at at time zone 'Africa/Nairobi') - interval '3 hours')::date
$$;

-- core.operating_day_bounds: [start, end) in UTC for a given operating day.
create or replace function core.operating_day_bounds(p_day date, out start_at timestamptz, out end_at timestamptz)
language sql stable strict parallel safe
set search_path = pg_catalog
as $$
    select (p_day::timestamp + interval '3 hours') at time zone 'Africa/Nairobi',
           ((p_day + 1)::timestamp + interval '3 hours') at time zone 'Africa/Nairobi'
$$;
