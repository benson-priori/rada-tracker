-- telemetry.retention_cut: the first day of the oldest month a retention of p_months keeps.
-- Callers: procedures only (telemetry.job_apply_retention, telemetry.job_prune_device_events).
-- Parameters: p_months (whole months kept before the current one; the callers refuse below 1).
-- Raises: nothing.
-- Invariants: whole UTC months, so the partition drops and the device-events prune cut at the same boundary.
create or replace function telemetry.retention_cut(p_months integer)
returns date
language sql stable
security definer set search_path = pg_catalog
as $$
    select (date_trunc('month', now() at time zone 'UTC') - p_months * interval '1 month')::date
$$;
