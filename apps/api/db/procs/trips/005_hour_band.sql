-- trips.hour_band: which three-hour band of the operating day an instant falls in, 0 to 7.
-- The operating day starts at 03:00 Nairobi (core.operating_day), so band 0 is 03:00 to 06:00, the morning
-- peak, and band 7 is midnight to 03:00. Expected takings are keyed by this rather than by clock hour, because
-- a route's fare pattern follows the working day, not the calendar.
-- Callers: procedures only (expected takings and the refresh job).
-- Parameters: p_at.
-- Raises: nothing.
-- Invariants: pure; always 0 to 7, so it can be a smallint column with a check constraint.
create or replace function trips.hour_band(p_at timestamptz)
returns smallint
language sql immutable
security invoker set search_path = pg_catalog
as $$
    select (floor(mod(extract(hour from (p_at at time zone 'Africa/Nairobi')) - 3 + 24, 24) / 3))::smallint
$$;
