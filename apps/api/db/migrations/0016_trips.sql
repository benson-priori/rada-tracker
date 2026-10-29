-- trips: the durable side of the trip engine. The engine itself is Python in the worker; what lives here is the
-- state it must not lose, the trips it produced, and the expected takings derived from them.
-- state is jsonb and carries its own engine_version, so the worker's algorithm can change without a migration.
-- A trip is identified by (vehicle_id, started_at), which is what makes a recomputed batch an update rather
-- than a duplicate: the engine is deterministic over the same positions, so the same trip keeps the same start.
create table trips.engine_states(
    vehicle_id uuid primary key references fleet.vehicles(id),
    tenant_id uuid not null references tenancy.tenants(id),
    state jsonb not null default '{}'::jsonb check (jsonb_typeof(state) = 'object'),
    cursor_time timestamptz,
    cursor_seq bigint,
    engine_version integer not null default 1,
    updated_at timestamptz not null default now()
);
alter table trips.engine_states enable row level security;
alter table trips.engine_states force row level security;

create table trips.trips(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    vehicle_id uuid not null references fleet.vehicles(id),
    imei text check (imei ~ '^[0-9]{15}$'),
    status text not null check (status in ('live', 'done', 'short')),
    started_at timestamptz not null,
    ended_at timestamptz,
    start_zone text check (length(start_zone) <= 60),
    end_zone text check (length(end_zone) <= 60),
    via jsonb not null default '[]'::jsonb check (jsonb_typeof(via) = 'array'),
    far_point jsonb check (far_point is null or jsonb_typeof(far_point) = 'object'),
    distance_m integer check (distance_m between 0 and 2000000),
    duration_s integer check (duration_s between 0 and 604800),
    max_speed integer check (max_speed between 0 and 300),
    stops integer check (stops between 0 and 1000),
    route_key text check (route_key ~ '^[a-z0-9-]{1,60}$'),
    zone_set_version integer,
    engine_version integer not null default 1,
    stale_close boolean not null default false,
    expected_cents integer check (expected_cents >= 0),
    taken_cents integer check (taken_cents >= 0),
    operating_day date not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (status = 'live' or ended_at is not null),
    check (ended_at is null or ended_at > started_at)
);
create unique index trips_one_per_start on trips.trips(vehicle_id, started_at);
create unique index trips_one_live_per_vehicle on trips.trips(vehicle_id) where status = 'live';
create index trips_by_day on trips.trips(tenant_id, operating_day, started_at desc);
create index trips_by_vehicle_day on trips.trips(vehicle_id, operating_day, started_at desc);
create index trips_by_route on trips.trips(tenant_id, route_key, started_at desc) where route_key is not null;
create index trips_live on trips.trips(tenant_id) where status = 'live';
alter table trips.trips enable row level security;
alter table trips.trips force row level security;

-- Expected takings per tenant, route and three-hour band of the operating day. Replaced wholesale by the
-- refresh job rather than accumulated, so a bad window can be recomputed by running it again.
create table trips.expected_takings(
    tenant_id uuid not null references tenancy.tenants(id),
    route_key text not null check (route_key ~ '^[a-z0-9-]{1,60}$'),
    hour_band smallint not null check (hour_band between 0 and 7),
    median_cents integer not null check (median_cents >= 0),
    n integer not null check (n > 0),
    updated_at timestamptz not null default now(),
    primary key (tenant_id, route_key, hour_band)
);
alter table trips.expected_takings enable row level security;
alter table trips.expected_takings force row level security;
