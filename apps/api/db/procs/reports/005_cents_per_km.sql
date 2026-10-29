-- reports.cents_per_km: money taken per kilometre, the one rule for every report (internal).
-- Callers: the reports procedures.
-- Parameters: p_taken (cents), p_km_m (metres).
-- Invariants: round(taken * 1000 / km_m), half up, in exact numeric arithmetic; null under 1,000 m, where the ratio
-- says nothing, and null when either input is. app renders it from the same shared vectors.
create or replace function reports.cents_per_km(p_taken bigint, p_km_m bigint)
returns bigint
language sql immutable parallel safe
set search_path = pg_catalog
as $$
    select case when p_km_m >= 1000 then round(p_taken::numeric * 1000 / p_km_m)::bigint end
$$;
