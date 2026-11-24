-- The checkpoints a judged trip was judged against (the checkpoint map, the user's "A, yes, fix it", 2026-11-03): one
-- row per checkpoint of its learned route, in driving order, with where it lies, when the trip first passed it, and
-- whether it counts toward checkpoints_passed. A snapshot, because a publish gives every route a new id and a set may
-- go, and a trip's judgement must not move with its route. Written whole with the trip by trips.trip_details_apply,
-- and gone with it. Row security reads each row's own tenant_id, which is its trip's by a composite key.
alter table trips.trips add unique (id, tenant_id);

create table trips.trip_checkpoints(
    trip_id uuid not null,
    tenant_id uuid not null references tenancy.tenants(id),
    idx smallint not null check (idx between 1 and 8),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    passed_at timestamptz check (isfinite(passed_at)),
    counted boolean not null default false,
    check (not counted or passed_at is not null),
    primary key (trip_id, idx),
    foreign key (trip_id, tenant_id) references trips.trips(id, tenant_id) on delete cascade
);
alter table trips.trip_checkpoints enable row level security;
alter table trips.trip_checkpoints force row level security;
