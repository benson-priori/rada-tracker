-- trips.is_history: whether a vehicle's trip started inside the history the legacy import brought in, before Rada
-- served that vehicle (trips.history_spans, [from_at, until)).
-- Callers: procedures only (trips.job_refresh_expected_takings, alerts.job_trip_payment_alerts). Not granted.
-- Parameters: p_vehicle, p_started_at.
-- Raises: nothing.
-- Invariants: nobody paid through Rada for a history trip, so it never sets what a route usually takes and never
-- raises a payment alert.
create or replace function trips.is_history(p_vehicle uuid, p_started_at timestamptz)
returns boolean
language sql stable
set search_path = pg_catalog, trips
as $$
    select exists (select 1 from trips.history_spans h
                   where h.vehicle_id = p_vehicle and p_started_at >= h.from_at and p_started_at < h.until)
$$;
