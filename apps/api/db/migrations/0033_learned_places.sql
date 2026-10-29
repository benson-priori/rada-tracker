-- fleet: learned places. The points where a tenant's trips turned back or stood a long time,
-- counted per tenant on the adapters' grid cell, so the owner can name, dismiss or promote them to a zone. The cell
-- is computed by the caller (micro-degrees floor-divided by the size, as fleet.place_cache) and stored as given, so
-- a learned place meets the global cache on (cell_size, cell_lat, cell_lon) for its default name without sharing a
-- row with it. A visit row per observed trip makes an observation idempotent: trip_id is the key. The name floor
-- is place_cache's; the procedures also refuse a phone number (alerts.phone_shaped). zone_id is the zone a
-- promotion added; deleting that zone from the draft clears it, and the place stays promoted.
create table fleet.learned_places(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    cell_size integer not null check (cell_size between 1 and 1000000),
    cell_lat integer not null check (cell_lat between -90000000 and 90000000),
    cell_lon integer not null check (cell_lon between -180000000 and 180000000),
    kind text not null check (kind in ('turn', 'stop')),
    name text check (char_length(name) between 1 and 80
                     and name !~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]'),
    name_source text check (name_source in ('geocoder', 'owner')),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    visits integer not null check (visits > 0),
    first_seen timestamptz not null,
    last_seen timestamptz not null,
    status text not null default 'candidate' check (status in ('candidate', 'dismissed', 'promoted')),
    zone_id uuid references fleet.zones(id) on delete set null,
    check ((name is null) = (name_source is null)),
    check (last_seen >= first_seen),
    check (status = 'promoted' or zone_id is null),
    unique (tenant_id, cell_size, cell_lat, cell_lon, kind)
);
create index learned_places_list on fleet.learned_places(tenant_id, status, visits desc, last_seen desc);
alter table fleet.learned_places enable row level security;
alter table fleet.learned_places force row level security;

create table fleet.learned_place_visits(
    trip_id uuid primary key references trips.trips(id) on delete cascade,
    tenant_id uuid not null references tenancy.tenants(id),
    place_id uuid not null references fleet.learned_places(id) on delete cascade,
    vehicle_id uuid not null references fleet.vehicles(id),
    at timestamptz not null,
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180)
);
create index learned_place_visits_by_place on fleet.learned_place_visits(place_id, at);
create index learned_place_visits_by_at on fleet.learned_place_visits(at);
alter table fleet.learned_place_visits enable row level security;
alter table fleet.learned_place_visits force row level security;
