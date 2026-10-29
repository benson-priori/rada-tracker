-- identity.login_events_since: login events after a point in time, oldest first, for the detection job.
-- Callers: rada_worker.
-- Parameters: p_since, p_limit (clamped to 1..10000).
-- Raises: nothing.
-- Invariants: read-only; phones appear only as their last three digits.
create or replace function identity.login_events_since(p_since timestamptz, p_limit integer default 1000)
returns table(id bigint, at timestamptz, kind text, outcome text, user_id uuid, phone_last3 text, ip text, user_agent text, meta jsonb)
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select e.id, e.at, e.kind, e.outcome, e.user_id, e.phone_last3, e.ip, e.user_agent, e.meta
    from identity.login_events e
    where e.at > coalesce(p_since, '-infinity'::timestamptz)
    order by e.id
    limit greatest(1, least(coalesce(p_limit, 1000), 10000))
$$;
