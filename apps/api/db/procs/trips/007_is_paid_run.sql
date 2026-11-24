-- trips.is_paid_run: whether a trip that ended for this reason is a run passengers paid for end to end.
-- Callers: procedures only (expected takings, the day's reckoning, the payment alerts), so the three cannot drift;
-- a new engine reason is one line here.
-- Parameters: p_reason (trips.trips.close_reason; null for a live trip).
-- Invariants: version 1 pays arrived and short_turn; version 2 pays arrived, Completed or Partial, and
-- returned_to_origin (the user, 2026-11-02). Neither version writes the other's paid reason, so one list serves
-- both, and trips.vehicle_days needs no rebuild: no stored row changed its answer.
create or replace function trips.is_paid_run(p_reason text) returns boolean
language sql immutable parallel safe
set search_path = pg_catalog
as $$
    select coalesce(p_reason in ('arrived', 'short_turn', 'returned_to_origin'), false)
$$;
