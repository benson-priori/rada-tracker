-- Learned routes (Stage B of trip engine version 2, the user's "go ahead with Stage B", 2026-11-02 night): the runs
-- a tenant's vehicles make between two termini, each with its checkpoints in driving order. A route is a child of a
-- published zone set, so the set's version covers the zones and the routes a trip was judged by. Both ends are zones
-- of the route's own set (a composite key); that they are termini is checked by the procedures that write routes,
-- because a published zone never changes. zone_sets.origin routes marks a set the learning published. Row security
-- reads each row's own tenant_id, so a zone's and a route's tenant is its set's, and a checkpoint's is its route's,
-- each by a composite key.
alter table fleet.zone_sets drop constraint zone_sets_origin_check;
alter table fleet.zone_sets add constraint zone_sets_origin_check check (origin in ('owner', 'auto', 'routes'));
alter table fleet.zone_sets add unique (id, tenant_id);
alter table fleet.zones
    add foreign key (zone_set_id, tenant_id) references fleet.zone_sets(id, tenant_id) on delete cascade;

create unique index zones_set_id on fleet.zones(zone_set_id, id);

create table fleet.zone_routes(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    zone_set_id uuid not null,
    origin_zone uuid not null,
    destination_zone uuid not null,
    confidence numeric(4, 3) not null check (confidence between 0 and 1),
    trips_seen integer not null check (trips_seen >= 0),
    days_seen integer not null check (days_seen >= 0),
    vehicles_seen integer not null check (vehicles_seen >= 0),
    learned_at timestamptz not null,
    check (origin_zone <> destination_zone),
    unique (id, tenant_id),
    foreign key (zone_set_id, tenant_id) references fleet.zone_sets(id, tenant_id) on delete cascade,
    foreign key (zone_set_id, origin_zone) references fleet.zones(zone_set_id, id) on delete cascade,
    foreign key (zone_set_id, destination_zone) references fleet.zones(zone_set_id, id) on delete cascade
);
create index zone_routes_by_set on fleet.zone_routes(zone_set_id, origin_zone, destination_zone);
create index zone_routes_by_destination on fleet.zone_routes(zone_set_id, destination_zone);
alter table fleet.zone_routes enable row level security;
alter table fleet.zone_routes force row level security;

create table fleet.zone_route_checkpoints(
    route_id uuid not null,
    idx smallint not null check (idx between 1 and 8),
    tenant_id uuid not null references tenancy.tenants(id),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    primary key (route_id, idx),
    foreign key (route_id, tenant_id) references fleet.zone_routes(id, tenant_id) on delete cascade
);
alter table fleet.zone_route_checkpoints enable row level security;
alter table fleet.zone_route_checkpoints force row level security;
