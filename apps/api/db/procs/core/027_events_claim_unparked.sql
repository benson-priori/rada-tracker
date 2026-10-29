-- core.events_claim_unparked: the consumer's events set to retry, in the shape of core.events_claim.
-- Callers: rada_worker (rada.core.outbox, its retry pass).
-- Parameters: p_consumer; p_limit (1..1000, default 100).
-- Raises: RD404 consumer_unknown.
-- Invariants: read-only and at-least-once: a row stays in retry until core.events_parked_done, or goes back to
-- parked through core.events_park. Ordered by delivery order, which is not the stream's position of the moment.
create or replace function core.events_claim_unparked(p_consumer text, p_limit integer default 100)
returns table(id bigint, aggregate text, type text, payload jsonb, created_at timestamptz)
language plpgsql stable
security definer set search_path = pg_catalog, core
as $$
begin
    if not exists (select 1 from core.event_cursors c where c.consumer = p_consumer) then
        raise exception 'no such consumer' using errcode = 'RD404', hint = 'consumer_unknown';
    end if;
    return query
        select e.id, e.aggregate, e.type, e.payload, e.created_at
        from core.events_parked p
        join core.events e on e.id = p.event_id
        where p.consumer = p_consumer and p.state = 'retry'
        order by e.xid, e.id
        limit greatest(1, least(p_limit, 1000));
end $$;
