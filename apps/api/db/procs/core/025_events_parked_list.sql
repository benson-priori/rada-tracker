-- core.events_parked_list: parked and retrying events, oldest park first, for an operator.
-- Callers: rada_worker (radactl, metrics).
-- Parameters: p_consumer (null for every consumer); p_limit (1..1000, default 100).
-- Raises: nothing.
-- Invariants: read-only; no payload, which may carry personal data and is not needed to decide on an unpark.
create or replace function core.events_parked_list(p_consumer text default null, p_limit integer default 100)
returns table(consumer text, event_id bigint, aggregate text, type text, attempts integer, error text, state text,
              parked_at timestamptz, created_at timestamptz)
language sql stable
security definer set search_path = pg_catalog, core
as $$
    select p.consumer, p.event_id, e.aggregate, e.type, p.attempts, p.error, p.state, p.parked_at, e.created_at
    from core.events_parked p
    join core.events e on e.id = p.event_id
    where p_consumer is null or p.consumer = p_consumer
    order by p.parked_at, p.consumer, p.event_id
    limit greatest(1, least(p_limit, 1000))
$$;
