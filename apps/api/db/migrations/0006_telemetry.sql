-- telemetry: raw packets (append-only), positions (partitioned monthly by time), device events, latest position.
-- Partitions are named <table>_YYYYMM over UTC months and created by telemetry.job_ensure_partitions;
-- the DEFAULT partitions catch rows for months without a partition so ingest never fails.
create sequence telemetry.positions_seq as bigint;
create table telemetry.positions(
    seq bigint not null default nextval('telemetry.positions_seq'),
    imei text not null check (imei ~ '^[0-9]{15}$'),
    time timestamptz not null,
    received_at timestamptz not null default now(),
    tenant_id uuid,
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    alt integer,
    angle integer,
    sats integer,
    speed integer,
    priority integer,
    event_io integer,
    io jsonb not null default '{}'::jsonb,
    io_hash uuid not null,
    quarantined boolean not null default false
) partition by range (time);
alter sequence telemetry.positions_seq owned by telemetry.positions.seq;
create unique index positions_dedupe on telemetry.positions(imei, time, lat, lon, io_hash);
create table telemetry.positions_default partition of telemetry.positions default;
alter table telemetry.positions enable row level security;
alter table telemetry.positions force row level security;

create sequence telemetry.raw_packets_seq as bigint;
create table telemetry.raw_packets(
    id bigint not null default nextval('telemetry.raw_packets_seq'),
    imei text not null check (imei ~ '^[0-9]{15}$'),
    received_at timestamptz not null default now(),
    peer text check (length(peer) <= 64),
    body bytea not null check (length(body) <= 70000),
    records integer not null check (records between 0 and 1000)
) partition by range (received_at);
alter sequence telemetry.raw_packets_seq owned by telemetry.raw_packets.id;
create index raw_packets_by_imei on telemetry.raw_packets(imei, received_at);
create table telemetry.raw_packets_default partition of telemetry.raw_packets default;

create function telemetry.block_change() returns trigger language plpgsql
set search_path = pg_catalog as $$
begin
    raise exception 'telemetry.raw_packets is append-only' using errcode = 'RD403', hint = 'raw_immutable';
end $$;
create trigger raw_packets_immutable before update or delete on telemetry.raw_packets
    for each row execute function telemetry.block_change();

create table telemetry.device_events(
    id bigint generated always as identity primary key,
    imei text not null check (imei ~ '^[0-9]{15}$'),
    tenant_id uuid,
    time timestamptz not null,
    received_at timestamptz not null default now(),
    kind text not null check (kind in ('ignition', 'clock_backwards')),
    value bigint,
    unique (imei, time, kind)
);
alter table telemetry.device_events enable row level security;
alter table telemetry.device_events force row level security;

create table telemetry.latest(
    imei text primary key references devices.devices(imei),
    tenant_id uuid,
    time timestamptz not null,
    received_at timestamptz not null,
    lat double precision not null,
    lon double precision not null,
    alt integer,
    angle integer,
    sats integer,
    speed integer,
    ignition integer,
    io jsonb not null default '{}'::jsonb,
    quarantined boolean not null default false
);
create index latest_by_tenant on telemetry.latest(tenant_id) where tenant_id is not null;
alter table telemetry.latest enable row level security;
alter table telemetry.latest force row level security;
