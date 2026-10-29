-- core.events_backlog: unacked outbox depth per registered consumer.
-- Callers: rada_worker (metrics, ops.health).
-- Parameters: none.
-- Raises: nothing.
-- Invariants: read-only; backlog is the exact number of committed events past the cursor (xid, id), including those
-- still waiting for an older open writer; oldest_pending is the creation time of the next event in delivery order;
-- parked is the number of the consumer's events set aside and waiting for an operator (a row an operator released
-- for retry is not counted, so an alert on parked clears once somebody acts).
drop function if exists core.events_backlog();
create or replace function core.events_backlog()
returns table(consumer text, last_id bigint, backlog bigint, oldest_pending timestamptz, parked bigint)
language sql stable
security definer set search_path = pg_catalog, core
as $$
    select c.consumer, c.last_id,
           (select count(*) from core.events e where (e.xid, e.id) > (c.last_xid, c.last_id)),
           (select e.created_at from core.events e where (e.xid, e.id) > (c.last_xid, c.last_id)
            order by e.xid, e.id limit 1),
           (select count(*) from core.events_parked p where p.consumer = c.consumer and p.state = 'parked')
    from core.event_cursors c
    order by c.consumer
$$;
