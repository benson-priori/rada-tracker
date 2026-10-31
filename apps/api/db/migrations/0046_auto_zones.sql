-- Automatic zones (the user, 2026-10-31: "the legacy system knew how to"). Rada learns each fleet's zones from a
-- public stage catalogue and from where its vehicles stop, and publishes them itself; the owner never has to.
-- fleet.stage_catalogues, stage_stops and stage_routes hold the catalogue, seed data staff may reload
-- (stage_catalogue, for super and ops). A stop or route missing from a reload goes inactive and is never deleted.
-- fleet.auto_zones is each tenant's automatic layer, sticky until the worker retires a key. fleet.zone_overrides
-- records what the owner did to an automatic zone (removed it, or edited it) and is never cleared automatically, so
-- an owner's decision is never undone. fleet.auto_night_spots are where each vehicle sleeps: an automatic terminus
-- covering one is published as an ordinary zone, never a main one.
-- zone_sets.origin tells the owner's publishes from the system's; based_on is the set a draft was copied from, so the
-- owner's publish can tell which automatic zones the owner removed or changed. zones.auto_key ties a zone to its
-- layer row.
-- alerts.settings.auto_zones_hold_days holds the no-payment SMS until a tenant's first automatic set is that old.
alter table fleet.zone_sets
    add column origin text not null default 'owner' check (origin in ('owner', 'auto')),
    add column based_on uuid references fleet.zone_sets(id);

alter table fleet.zones
    add column auto_key text check (auto_key ~ '^(stop:[a-z0-9-]{1,40}:[!-~]{1,40}|cell:[0-9]{1,7}:-?[0-9]{1,9}:-?[0-9]{1,10})$');
create unique index zones_auto_key on fleet.zones(zone_set_id, auto_key) where auto_key is not null;

insert into identity.permission_matrix(kind, role, perm)
values ('staff', 'super', 'stage_catalogue'), ('staff', 'ops', 'stage_catalogue');

create table fleet.stage_catalogues(
    key text primary key check (key ~ '^[a-z0-9-]{1,40}$'),
    title text not null check (length(title) between 1 and 120),
    licence text not null check (length(licence) between 1 and 40),
    attribution text not null default '' check (length(attribution) <= 500),
    source_url text not null default '' check (length(source_url) <= 300),
    data_date date,
    active boolean not null default true,
    updated_by uuid references identity.users(id),
    updated_at timestamptz not null default now()
);

create table fleet.stage_stops(
    catalogue text not null references fleet.stage_catalogues(key),
    stop_id text not null check (stop_id ~ '^[!-~]{1,40}$'),
    name text not null check (length(name) between 1 and 200),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    radius_m integer not null check (radius_m between 15 and 150),
    active boolean not null default true,
    updated_at timestamptz not null default now(),
    primary key (catalogue, stop_id)
);

create table fleet.stage_routes(
    catalogue text not null references fleet.stage_catalogues(key),
    route_id text not null check (route_id ~ '^[!-~]{1,40}$'),
    name text not null check (length(name) between 1 and 200),
    short_name text check (length(short_name) between 1 and 40),
    direction_id smallint check (direction_id in (0, 1)),
    headsign text check (length(headsign) between 1 and 200),
    stops text[] not null check (cardinality(stops) between 2 and 300),
    active boolean not null default true,
    updated_at timestamptz not null default now(),
    primary key (catalogue, route_id)
);

create table fleet.auto_zones(
    tenant_id uuid not null references tenancy.tenants(id),
    auto_key text not null check (auto_key ~ '^(stop:[a-z0-9-]{1,40}:[!-~]{1,40}|cell:[0-9]{1,7}:-?[0-9]{1,9}:-?[0-9]{1,10})$'),
    name text not null check (length(name) between 1 and 60),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    radius_m integer not null check (radius_m between 20 and 20000),
    main boolean not null default false,
    first_seen timestamptz not null default now(),
    last_seen timestamptz not null default now(),
    retired_at timestamptz,
    primary key (tenant_id, auto_key)
);
alter table fleet.auto_zones enable row level security;
alter table fleet.auto_zones force row level security;

create table fleet.zone_overrides(
    tenant_id uuid not null references tenancy.tenants(id),
    auto_key text not null check (auto_key ~ '^(stop:[a-z0-9-]{1,40}:[!-~]{1,40}|cell:[0-9]{1,7}:-?[0-9]{1,9}:-?[0-9]{1,10})$'),
    kind text not null check (kind in ('removed', 'edited')),
    name text check (length(name) between 1 and 60),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    radius_m integer not null check (radius_m between 20 and 20000),
    main boolean not null default false,
    zone_set_id uuid not null references fleet.zone_sets(id),
    decided_by uuid references identity.users(id),
    decided_at timestamptz not null default now(),
    primary key (tenant_id, auto_key),
    check ((kind = 'edited') = (name is not null))
);
alter table fleet.zone_overrides enable row level security;
alter table fleet.zone_overrides force row level security;

create table fleet.auto_night_spots(
    vehicle_id uuid not null references fleet.vehicles(id),
    idx smallint not null check (idx between 1 and 5),
    tenant_id uuid not null references tenancy.tenants(id),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    radius_m integer not null check (radius_m between 20 and 2000),
    updated_at timestamptz not null default now(),
    primary key (vehicle_id, idx)
);
create index auto_night_spots_by_tenant on fleet.auto_night_spots(tenant_id);
alter table fleet.auto_night_spots enable row level security;
alter table fleet.auto_night_spots force row level security;

create index zone_sets_first_auto on fleet.zone_sets(tenant_id, published_at) where origin = 'auto';

alter table alerts.settings
    add column auto_zones_hold_days integer not null default 3 check (auto_zones_hold_days between 0 and 30);
