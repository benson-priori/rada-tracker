-- core.events_retire: forget a consumer that will never claim again, so it stops holding back the prune.
-- Callers: rada_owner only (docs/runbooks/db-outbox.md); no process role, so a typo or a peek cannot pin pruning
-- and a worker cannot drop another consumer's parked events.
-- Parameters: p_consumer.
-- Raises: RD404 consumer_unknown.
-- Invariants: irreversible on purpose: the consumer's parked events go with it, and registering the name again
-- starts a new cursor. Audited (core.events_retire, with the consumer, its last acked event and how many parks
-- went with it).
create or replace function core.events_retire(p_consumer text) returns void
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_parks integer;
    v_last bigint;
begin
    select count(*) into v_parks from core.events_parked p where p.consumer = p_consumer;
    delete from core.event_cursors c where c.consumer = p_consumer returning c.last_id into v_last;
    if not found then
        raise exception 'no such consumer' using errcode = 'RD404', hint = 'consumer_unknown';
    end if;
    perform audit.record(null, null, 'core.events_retire',
                         jsonb_build_object('consumer', p_consumer, 'last_id', v_last, 'parks', v_parks));
end $$;
