-- core.events_append: write one outbox event inside the caller's transaction.
-- Callers: procedures in any module (never directly by a process role). The column default records the writing
-- transaction (xid), which is what the claim orders and fences on.
create or replace function core.events_append(p_aggregate text, p_type text, p_payload jsonb default '{}'::jsonb)
returns bigint
language sql volatile
security definer set search_path = pg_catalog, core
as $$
    insert into core.events(aggregate, type, payload) values (p_aggregate, p_type, coalesce(p_payload, '{}'::jsonb))
    returning id
$$;

-- core.events_claim: next batch of events after the consumer's cursor, in commit-safe order.
-- Callers: rada_worker. At-least-once: the cursor moves only in core.events_ack.
-- Only events of transactions older than every transaction still writing are delivered, ordered by (xid, id). An
-- open writer delays the events behind it and can never be passed. The horizon is read before the query, so every
-- transaction below it had finished when the query's snapshot was taken and its events are visible to it. The
-- horizon is cluster-wide: a writer in any database on the cluster holds it. core.events_rebase runs first, one
-- batch of at most 10000 events, so xids restored from another cluster cannot hide new events behind the cursor;
-- while restored events remain to be rewritten the claim delivers nothing, and each later claim rewrites the next
-- batch, so a restore of millions of events heals over a few hundred claims without holding any lock appends need.
-- One claimer per consumer: a claim whose cursor another transaction holds returns no rows at once rather than
-- waiting for it. The claim remembers the last event it delivered (claimed_xid, claimed_id), which bounds the ack
-- and the park. A consumer registers first (core.events_register); an unknown one is RD404 consumer_unknown, so a
-- misspelt name cannot create a cursor that would hold the prune for ever.
create or replace function core.events_claim(p_consumer text, p_limit integer default 100)
returns table(id bigint, aggregate text, type text, payload jsonb, created_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_xid xid8;
    v_last bigint;
    v_horizon xid8;
begin
    if not exists (select 1 from core.event_cursors c where c.consumer = p_consumer) then
        raise exception 'no such consumer' using errcode = 'RD404', hint = 'consumer_unknown';
    end if;
    perform core.events_rebase(10000);
    if core.events_from_another_cluster() then
        return;
    end if;
    select c.last_xid, c.last_id into v_xid, v_last
    from core.event_cursors c where c.consumer = p_consumer for update skip locked;
    if not found then
        return;
    end if;
    v_horizon := pg_snapshot_xmin(pg_current_snapshot());
    return query
        with b as (
            select e.id, e.aggregate, e.type, e.payload, e.created_at, e.xid
            from core.events e
            where (e.xid, e.id) > (v_xid, v_last) and e.xid < v_horizon
            order by e.xid, e.id
            limit greatest(1, least(p_limit, 1000))
        ), m as (
            update core.event_cursors c set claimed_xid = t.xid, claimed_id = t.id
            from (select b.xid, b.id from b order by b.xid desc, b.id desc limit 1) t
            where c.consumer = p_consumer
              and (c.claimed_xid is null or (t.xid, t.id) > (c.claimed_xid, c.claimed_id))
        )
        select b.id, b.aggregate, b.type, b.payload, b.created_at from b order by b.xid, b.id;
end $$;

-- core.events_ack: move the consumer cursor to the given event. Never backwards, and never past the last event a
-- claim delivered, so a stray or unknown id cannot skip events no claim handed out. Delivered events were below the
-- horizon when claimed, so the ack needs no horizon of its own. An unknown consumer is RD404 consumer_unknown.
create or replace function core.events_ack(p_consumer text, p_last_id bigint) returns void
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
begin
    update core.event_cursors c set last_xid = e.xid, last_id = e.id, updated_at = now()
    from core.events e
    where c.consumer = p_consumer and e.id = p_last_id
      and (e.xid, e.id) > (c.last_xid, c.last_id)
      and (e.xid, e.id) <= (c.claimed_xid, c.claimed_id);
    if not found and not exists (select 1 from core.event_cursors c where c.consumer = p_consumer) then
        raise exception 'no such consumer' using errcode = 'RD404', hint = 'consumer_unknown';
    end if;
end $$;
