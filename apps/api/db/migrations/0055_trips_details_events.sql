-- What engine version 2 knows about a trip beyond its row's core: the threshold version it was judged under, the
-- device odometer at departure and arrival (a uint32 in metres), where its km came from, and how many checkpoints it
-- passed of how many. All nullable: version 1 trips and older rows have none. Arrival may read below departure (a
-- device swap or an odometer reset), so there is no cross check; a refusal there would fail the batch for ever.
alter table trips.trips
    add column threshold_version integer references trips.engine_thresholds(version),
    add column departure_odometer_m bigint check (departure_odometer_m between 0 and 4294967295),
    add column arrival_odometer_m bigint check (arrival_odometer_m between 0 and 4294967295),
    add column km_source text check (km_source in ('can', 'gps')),
    add column checkpoints_passed smallint,
    add column checkpoints_total smallint,
    add constraint trips_checkpoints_counted check (
        (checkpoints_passed is null) = (checkpoints_total is null)
        and checkpoints_passed between 0 and checkpoints_total and checkpoints_total <= 1000);

-- A trip's timeline as the engine saw it, in order. A trip's events are replaced whole on every write of the trip,
-- so a re-sent or rebuilt trip never doubles them, and they go with the trip when it is deleted.
create table trips.trip_events(
    trip_id uuid not null references trips.trips(id) on delete cascade,
    tenant_id uuid not null references tenancy.tenants(id),
    seq smallint not null check (seq between 1 and 100),
    type text not null check (type in ('departed', 'checkpoint', 'arrived', 'closed')),
    at timestamptz not null,
    zone text check (length(zone) <= 60),
    primary key (trip_id, seq)
);
alter table trips.trip_events enable row level security;
alter table trips.trip_events force row level security;
