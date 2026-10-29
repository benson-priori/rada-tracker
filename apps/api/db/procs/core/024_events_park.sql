-- core.events_park: set aside an event a consumer's handler keeps failing on, and move the cursor past it.
-- Callers: rada_worker (rada.core.outbox, after max_attempts failures in a row, and after a failed retry).
-- Parameters: p_consumer; p_event_id; p_attempts, how many times it failed (1..1000); p_error, the failure's code,
--   never its message (^[a-z][a-z0-9_]{0,63}$).
-- Raises: RD400 attempts_invalid, error_invalid; RD404 consumer_unknown; RD409 park_not_head.
-- Invariants:
--  1. From the stream only the consumer's next event, and one a claim delivered, may be parked, so a park never
--     skips an event no handler saw. The row and the cursor move commit together.
--  2. An event this consumer already parked may be parked again from anywhere: one in retry goes back to parked
--     with the new attempts and error, and a repeat of a park that landed changes nothing. If it is also the head
--     (a rebase delivered it again), the cursor moves past it as well.
create or replace function core.events_park(p_consumer text, p_event_id bigint, p_attempts integer, p_error text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_c core.event_cursors;
    v_e core.events;
    v_state text;
begin
    if p_attempts is null or p_attempts not between 1 and 1000 then
        raise exception 'attempts are 1..1000' using errcode = 'RD400', hint = 'attempts_invalid';
    end if;
    if p_error is null or p_error !~ '^[a-z][a-z0-9_]{0,63}$' then
        raise exception 'the error is a code of 1..64 characters from a-z 0-9 _, starting with a letter'
            using errcode = 'RD400', hint = 'error_invalid';
    end if;
    select * into v_c from core.event_cursors c where c.consumer = p_consumer for update;
    if not found then
        raise exception 'no such consumer' using errcode = 'RD404', hint = 'consumer_unknown';
    end if;
    select * into v_e from core.events e
    where (e.xid, e.id) > (v_c.last_xid, v_c.last_id)
    order by e.xid, e.id
    limit 1;
    select p.state into v_state from core.events_parked p
    where p.consumer = p_consumer and p.event_id = p_event_id
    for update;
    if v_e.id is not distinct from p_event_id
       and coalesce((v_e.xid, v_e.id) <= (v_c.claimed_xid, v_c.claimed_id), false) then
        update core.event_cursors c set last_xid = v_e.xid, last_id = v_e.id, updated_at = now()
        where c.consumer = p_consumer;
    elsif v_state is null then
        raise exception 'only the consumer''s next delivered event can be parked'
            using errcode = 'RD409', hint = 'park_not_head';
    end if;
    if v_state is null then
        insert into core.events_parked(consumer, event_id, attempts, error, state)
        values (p_consumer, p_event_id, p_attempts, p_error, 'parked');
    elsif v_state = 'retry' then
        update core.events_parked p
        set state = 'parked', attempts = p_attempts, error = p_error, parked_at = now(), unparked_at = null
        where p.consumer = p_consumer and p.event_id = p_event_id;
    end if;
end $$;
