-- core.events_parked_done: a retried event was handled, so its park ends.
-- Callers: rada_worker (rada.core.outbox, its retry pass).
-- Parameters: p_consumer; p_event_id.
-- Raises: RD404 consumer_unknown; RD409 park_not_retrying.
-- Invariants: only a row in retry ends, so a park nobody released cannot be cleared by mistake; a repeat finds no
-- row and is a no-op. The event itself goes with the next prune once it is old enough.
create or replace function core.events_parked_done(p_consumer text, p_event_id bigint) returns void
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
begin
    if not exists (select 1 from core.event_cursors c where c.consumer = p_consumer) then
        raise exception 'no such consumer' using errcode = 'RD404', hint = 'consumer_unknown';
    end if;
    delete from core.events_parked p
    where p.consumer = p_consumer and p.event_id = p_event_id and p.state = 'retry';
    if not found and exists (select 1 from core.events_parked p
                             where p.consumer = p_consumer and p.event_id = p_event_id) then
        raise exception 'the event is parked, not set to retry' using errcode = 'RD409', hint = 'park_not_retrying';
    end if;
end $$;
