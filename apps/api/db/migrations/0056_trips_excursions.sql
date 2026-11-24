-- Engine version 2's excursions: a vehicle that left a terminus and came back, or was lost, before it confirmed a
-- trip (a fuel run, a loop round the block). Each is the vehicle's own record, keyed by when it left, so a re-sent
-- or rebuilt excursion replaces the stored one instead of adding a second. A null returned_at is one that never
-- came back.
create table trips.excursions(
    vehicle_id uuid not null references fleet.vehicles(id),
    tenant_id uuid not null references tenancy.tenants(id),
    zone text not null check (length(zone) between 1 and 60),
    exited_at timestamptz not null,
    returned_at timestamptz check (returned_at > exited_at),
    distance_m integer not null check (distance_m >= 0),
    engine_version integer not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (vehicle_id, exited_at)
);
alter table trips.excursions enable row level security;
alter table trips.excursions force row level security;
