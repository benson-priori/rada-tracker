-- alerts.next_opday_start: the moment the operating day after the one p_at falls in begins (03:00 Nairobi).
-- Internal: when a tenant-capped notification may be tried again, and what an SMS budget refusal points at.
create or replace function alerts.next_opday_start(p_at timestamptz) returns timestamptz
language sql stable strict parallel safe
set search_path = pg_catalog
as $$
    select (core.operating_day_bounds(core.operating_day(p_at))).end_at
$$;
