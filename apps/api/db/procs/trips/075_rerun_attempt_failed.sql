-- trips.rerun_attempt_failed: send a queued vehicle-day whose re-run failed to the back of the re-run work list.
-- Callers: rada_worker (the re-run job, after a row failed for a reason of its own: never rerun_none, rerun_not_ready,
-- rerun_stale or engine_moved, which leave the row to be listed again as it is, and never an outage).
-- Parameters: p_vehicle, p_day.
-- Raises: nothing.
-- Invariants: only queued_at moves, to now(), which is what trips.rerun_work_list orders by, so a row that fails every
-- time takes one slot per pass over the queue instead of heading every page, and enough of them cannot starve the
-- rest. late_from, revision and touched_at are untouched, so the next attempt reads the same window, and a late batch
-- stored meanwhile still makes an apply built before it rerun_stale. A row already gone (another worker's apply took
-- it) stays gone. The queue carries no tenant and no RLS.
create or replace function trips.rerun_attempt_failed(p_vehicle uuid, p_day date)
returns void
language sql volatile
security definer set search_path = pg_catalog, trips
as $$
    update trips.rerun_queue set queued_at = now() where vehicle_id = p_vehicle and day = p_day;
$$;
