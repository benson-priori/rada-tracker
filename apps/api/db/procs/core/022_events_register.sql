-- core.events_register: make a consumer known to the outbox, starting at the head or the tail.
-- Callers: rada_worker (rada.core.outbox at start-up, before the first claim).
-- Parameters: p_consumer, the name (^[a-z][a-z0-9_.:-]{0,63}$); p_start, required: 'head' delivers every event still
--   kept, 'tail' starts after the newest event a claim could deliver now.
-- Raises: RD400 consumer_invalid, start_invalid.
-- Invariants: a cursor row is a registration, and every registered consumer holds back the prune; registering again
-- is a no-op and never moves the cursor, so a restart cannot skip or replay anything. Events of writers still open
-- are after a tail cursor, so tail never drops an event that commits late.
create or replace function core.events_register(p_consumer text, p_start text) returns void
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_xid xid8;
    v_id bigint;
begin
    if p_consumer is null or p_consumer !~ '^[a-z][a-z0-9_.:-]{0,63}$' then
        raise exception 'a consumer name is 1..64 characters from a-z 0-9 _ . : -, starting with a letter'
            using errcode = 'RD400', hint = 'consumer_invalid';
    end if;
    if p_start is null or p_start not in ('head', 'tail') then
        raise exception 'start is head or tail' using errcode = 'RD400', hint = 'start_invalid';
    end if;
    if exists (select 1 from core.event_cursors c where c.consumer = p_consumer) then
        return;
    end if;
    if p_start = 'tail' then
        select e.xid, e.id into v_xid, v_id
        from core.events e
        where e.xid < pg_snapshot_xmin(pg_current_snapshot())
        order by e.xid desc, e.id desc
        limit 1;
    end if;
    insert into core.event_cursors(consumer, last_xid, last_id)
    values (p_consumer, coalesce(v_xid, '0'), coalesce(v_id, 0))
    on conflict do nothing;
end $$;
