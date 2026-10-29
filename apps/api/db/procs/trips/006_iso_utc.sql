-- trips.iso_utc: a timestamp as the fixed-width UTC text the trip engine writes (2026-10-17T06:12:03.000000+00:00).
-- Callers: procedures only, when the database writes an event the engine could also have written.
-- Parameters: p_at.
-- Raises: nothing; null in, null out.
-- Invariants: pure; fixed microsecond width, so a text sort of these strings is a time sort.
create or replace function trips.iso_utc(p_at timestamptz)
returns text
language sql stable
security invoker set search_path = pg_catalog
as $$
    select to_char(p_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"')
$$;
