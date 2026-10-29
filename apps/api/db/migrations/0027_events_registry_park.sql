-- core.events: a registry of consumers, an ack bounded by what a claim delivered, and a durable park for events a
-- consumer cannot handle (ADR-0032, amendment of 2026-10-23).
-- The claimed pair is the last event a claim delivered past the cursor; null means nothing was delivered past it,
-- so a cursor written before this migration acks only after its next claim (at-least-once redelivers that batch).
alter table core.event_cursors
    add column claimed_xid xid8,
    add column claimed_id bigint,
    add constraint event_cursors_claimed_pair check ((claimed_xid is null) = (claimed_id is null)),
    add constraint event_cursors_claimed_ahead check ((claimed_xid, claimed_id) >= (last_xid, last_id)),
    add constraint event_cursors_consumer_check check (consumer ~ '^[a-z][a-z0-9_.:-]{0,63}$');

-- A parked event is behind its consumer's cursor and waits here for an operator; state retry hands it back through
-- core.events_claim_unparked. The foreign key keeps the prune from deleting it.
create table core.events_parked(
    consumer text not null references core.event_cursors(consumer) on delete cascade,
    event_id bigint not null references core.events(id),
    attempts integer not null check (attempts between 1 and 1000),
    error text not null check (error ~ '^[a-z][a-z0-9_]{0,63}$'),
    state text not null check (state in ('parked', 'retry')),
    parked_at timestamptz not null default now(),
    unparked_at timestamptz,
    primary key (consumer, event_id),
    check ((state = 'retry') = (unparked_at is not null))
);
create index events_parked_by_event on core.events_parked(event_id);
