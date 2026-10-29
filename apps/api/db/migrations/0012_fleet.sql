-- fleet: vehicles, their effective-dated payment targets and device links, and versioned zone sets.
-- A payment target and a device link are rows with a validity window, never columns, because a payment is
-- matched against the target that was in force when it arrived and a trip belongs to the device that was on the
-- vehicle then. There is no foreign key to devices.devices: that table is under force row level security, and a
-- constraint referencing such a table cannot be validated by a restore (ADR-0025, migration 0010), so
-- fleet.vehicle_link_device verifies the device itself.
create table fleet.vehicles(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    plate text not null unique check (plate ~ '^[A-Z0-9][A-Z0-9 -]{1,15}$'),
    model text check (length(model) between 1 and 60),
    seats integer check (seats between 1 and 80),
    status text not null default 'active' check (status in ('active', 'sold', 'retired')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index vehicles_by_tenant on fleet.vehicles(tenant_id, plate);
alter table fleet.vehicles enable row level security;
alter table fleet.vehicles force row level security;

create table fleet.vehicle_payment_targets(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    vehicle_id uuid not null references fleet.vehicles(id),
    kind text not null check (kind in ('till', 'paybill')),
    till text check (till ~ '^[0-9]{5,9}$'),
    paybill text check (paybill ~ '^[0-9]{5,9}$'),
    account_ref text check (account_ref ~ '^[A-Za-z0-9 /-]{1,20}$'),
    effective_from timestamptz not null,
    effective_to timestamptz,
    set_by uuid not null references identity.users(id),
    created_at timestamptz not null default now(),
    check (effective_to is null or effective_to > effective_from),
    check ((kind = 'till' and till is not null and paybill is null and account_ref is null)
        or (kind = 'paybill' and paybill is not null and account_ref is not null and till is null))
);
create unique index payment_targets_one_open on fleet.vehicle_payment_targets(vehicle_id) where effective_to is null;
create index payment_targets_by_vehicle on fleet.vehicle_payment_targets(vehicle_id, effective_from desc);
create index payment_targets_by_till on fleet.vehicle_payment_targets(till, effective_from desc) where kind = 'till';
create index payment_targets_by_paybill on fleet.vehicle_payment_targets(paybill, effective_from desc) where kind = 'paybill';
alter table fleet.vehicle_payment_targets enable row level security;
alter table fleet.vehicle_payment_targets force row level security;

create table fleet.vehicle_devices(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    vehicle_id uuid not null references fleet.vehicles(id),
    imei text not null check (imei ~ '^[0-9]{15}$'),
    effective_from timestamptz not null,
    effective_to timestamptz,
    linked_by uuid references identity.users(id),
    created_at timestamptz not null default now(),
    check (effective_to is null or effective_to > effective_from)
);
create unique index vehicle_devices_one_open_per_vehicle on fleet.vehicle_devices(vehicle_id) where effective_to is null;
create unique index vehicle_devices_one_open_per_imei on fleet.vehicle_devices(imei) where effective_to is null;
create index vehicle_devices_by_imei on fleet.vehicle_devices(imei, effective_from desc);
alter table fleet.vehicle_devices enable row level security;
alter table fleet.vehicle_devices force row level security;

create table fleet.zone_sets(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    version integer,
    status text not null default 'draft' check (status in ('draft', 'published')),
    created_by uuid references identity.users(id),
    created_at timestamptz not null default now(),
    published_at timestamptz,
    check ((status = 'draft' and version is null and published_at is null)
        or (status = 'published' and version is not null and published_at is not null))
);
create unique index zone_sets_one_draft on fleet.zone_sets(tenant_id) where status = 'draft';
create unique index zone_sets_version on fleet.zone_sets(tenant_id, version) where version is not null;
alter table fleet.zone_sets enable row level security;
alter table fleet.zone_sets force row level security;

create table fleet.zones(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    zone_set_id uuid not null references fleet.zone_sets(id) on delete cascade,
    name text not null check (length(name) between 1 and 60),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    radius_m integer not null check (radius_m between 20 and 20000),
    main boolean not null default false,
    created_at timestamptz not null default now()
);
create unique index zones_one_main on fleet.zones(zone_set_id) where main;
create index zones_by_set on fleet.zones(zone_set_id, name);
alter table fleet.zones enable row level security;
alter table fleet.zones force row level security;
