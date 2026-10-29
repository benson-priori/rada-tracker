-- payments.inbox_stuck_after: how long an inbox row may wait for a verdict before it counts as stuck (internal).
-- Callers: payments.job_invariants (inbox_stuck) and alerts.job_trip_payment_alerts (a stuck row stops holding
-- back every tenant's trips once newer rows have verdicts), so the two agree on what stuck means.
create or replace function payments.inbox_stuck_after()
returns interval
language sql immutable
set search_path = pg_catalog
as $$
    select interval '15 minutes'
$$;
