-- devices: tracker inventory, rejected connections, command queue, model profiles, command verb allowlist.
create table devices.profiles(
    model text primary key check (model ~ '^[A-Z0-9]{3,16}$'),
    name text not null check (length(name) between 1 and 60),
    params jsonb not null default '{}'::jsonb check (jsonb_typeof(params) = 'object'),
    updated_at timestamptz not null default now()
);
insert into devices.profiles(model, name, params) values
    ('FMB140', 'psv-standard-v4', '{"1000": "300", "2006": "0"}'),
    ('FMB150', 'psv-standard-v4', '{"1000": "300", "2006": "0"}');

create table devices.devices(
    imei text primary key check (imei ~ '^[0-9]{15}$'),
    model text not null references devices.profiles(model),
    sim_iccid text unique check (sim_iccid ~ '^[0-9]{18,22}$'),
    firmware text check (length(firmware) <= 64),
    profile text check (length(profile) <= 60),
    status text not null default 'stock'
        check (status in ('stock', 'assigned', 'online', 'offline', 'tamper', 'retired')),
    tenant_id uuid references tenancy.tenants(id),
    plate text check (plate ~ '^[A-Z0-9 -]{2,16}$'),
    first_seen timestamptz,
    last_seen timestamptz,
    peer text check (length(peer) <= 64),
    online boolean not null default false,
    quarantined boolean not null default false,
    attested_iccid text check (attested_iccid ~ '^[0-9]{18,22}$'),
    attested_at timestamptz,
    commissioned_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (status <> 'stock' or tenant_id is null),
    check (status not in ('assigned', 'online', 'offline') or tenant_id is not null)
);
create index devices_by_tenant on devices.devices(tenant_id) where tenant_id is not null;
create index devices_by_status on devices.devices(status);
alter table devices.devices enable row level security;
alter table devices.devices force row level security;

create table devices.rejected_connections(
    imei text primary key check (length(imei) between 1 and 32),
    attempts integer not null default 1 check (attempts > 0),
    first_seen timestamptz not null default now(),
    last_seen timestamptz not null default now(),
    peer text check (length(peer) <= 64)
);
create index rejected_by_last_seen on devices.rejected_connections(last_seen desc);

create table devices.commands(
    id bigint generated always as identity primary key,
    imei text not null references devices.devices(imei),
    tenant_id uuid references tenancy.tenants(id),
    command text not null check (length(command) between 1 and 1000),
    status text not null default 'queued'
        check (status in ('queued', 'sent', 'answered', 'timeout', 'expired', 'cancelled')),
    source text not null check (length(source) between 1 and 32),
    actor uuid references identity.users(id),
    created_at timestamptz not null default now(),
    sent_at timestamptz,
    answered_at timestamptz,
    response text check (length(response) <= 65536),
    check (status not in ('sent', 'answered', 'timeout') or sent_at is not null),
    check ((status = 'answered') = (answered_at is not null))
);
create index commands_queue on devices.commands(imei, status, id);
create unique index commands_one_in_flight on devices.commands(imei) where status = 'sent';
create index commands_queued_by_created on devices.commands(created_at) where status = 'queued';
create index commands_by_tenant on devices.commands(tenant_id, id desc) where tenant_id is not null;
alter table devices.commands enable row level security;
alter table devices.commands force row level security;

create table devices.command_verbs(
    verb text primary key check (verb ~ '^[a-z0-9_]{1,32}$'),
    tenant_allowed boolean not null default false
);
insert into devices.command_verbs(verb, tenant_allowed) values
    ('getinfo', true), ('getgps', true), ('getver', true), ('getstatus', true), ('getparam', true),
    ('getio', true), ('getrecord', true), ('battery', true),
    ('setparam', false), ('cpureset', false), ('flush', false), ('deleterecords', false), ('sdformat', false),
    ('fwupdate', false), ('setdigout', false), ('towingreact', false);
