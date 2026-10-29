-- core: outbox events, consumer cursors, feature flags.
create table core.events(
    id bigint generated always as identity primary key,
    aggregate text not null,
    type text not null,
    payload jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);
create index events_by_aggregate on core.events(aggregate, id);

create table core.event_cursors(
    consumer text primary key,
    last_id bigint not null default 0,
    updated_at timestamptz not null default now()
);

create table core.feature_flags(
    name text primary key,
    enabled boolean not null default false,
    note text
);
