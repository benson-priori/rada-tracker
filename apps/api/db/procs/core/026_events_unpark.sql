-- core.events_unpark: hand a parked event back to its consumer through the retry channel.
-- Callers: rada_worker (radactl, once the cause is fixed).
-- Parameters: p_consumer; p_event_id.
-- Raises: RD404 parked_not_found.
-- Invariants: the cursor never moves back; the event comes again through core.events_claim_unparked, out of stream
-- order. Unparking an event already in retry is a no-op. Each release is audited (core.events_unpark, with the
-- consumer, the event and its attempts), since it is an operator's decision to deliver an event again.
create or replace function core.events_unpark(p_consumer text, p_event_id bigint) returns void
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_attempts integer;
begin
    update core.events_parked p set state = 'retry', unparked_at = now()
    where p.consumer = p_consumer and p.event_id = p_event_id and p.state = 'parked'
    returning p.attempts into v_attempts;
    if found then
        perform audit.record(null, null, 'core.events_unpark',
                             jsonb_build_object('consumer', p_consumer, 'event_id', p_event_id,
                                                'attempts', v_attempts));
    elsif not exists (select 1 from core.events_parked p
                      where p.consumer = p_consumer and p.event_id = p_event_id) then
        raise exception 'no such parked event' using errcode = 'RD404', hint = 'parked_not_found';
    end if;
end $$;
