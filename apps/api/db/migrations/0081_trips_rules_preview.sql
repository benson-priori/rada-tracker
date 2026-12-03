-- The rules preview (the user's "Yes, build it", 2026-12-03): before a fleet decides whether to move to new trip
-- rules, it sees, vehicle by vehicle and day by day, the trips as built next to the trips the proposed rules would
-- build from the same GPS. Nothing here touches trips.trips; going live stays a separate, explicit step.
--
--  1. trips.rules_proposals: the rules on offer, platform-wide and append-only like trips.engine_thresholds. A
--     proposal names the engine and the few thresholds it changes on top of the version in force; the keys allowed
--     are the ones the replay knows. Seeded with the candidate staff compared on 2026-12-03.
--  2. trips.rules_previews: one row per nightly build for a fleet, with what it compared (window, zone set, live
--     engine and thresholds, proposal). The last seven are kept, so each night's copy of the trips as built
--     survives a later rebuild for a week.
--  3. trips.rules_preview_trips: both sides' trips of a build, gone with it.

create table trips.rules_proposals(
    version integer primary key check (version >= 1),
    engine_version smallint not null check (engine_version in (2, 3)),
    overrides jsonb not null check (jsonb_typeof(overrides) = 'object'
        and overrides - array['loop_max_m', 'loop_merge_s', 'arrive_min_stay_s', 'arrive_stay_m', 'park_radius_m',
                              'edge_m'] = '{}'::jsonb),
    note text not null check (char_length(note) between 1 and 500),
    created_by uuid,
    created_at timestamptz not null default now()
);

insert into trips.rules_proposals(version, engine_version, overrides, note) values
    (1, 3, '{"arrive_min_stay_s": 60, "arrive_stay_m": 50, "park_radius_m": 4000, "edge_m": 150}',
     'Engine 3; a trip arrives after 60 s standing within 50 m of a terminus or its 150 m edge; a run that stays '
     'within 4 km of where it left is a yard move, not a trip');

create table trips.rules_previews(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    built_at timestamptz not null default now(),
    from_at timestamptz not null check (isfinite(from_at)),
    until_at timestamptz not null check (isfinite(until_at)),
    zone_set_version integer,
    live_engine smallint not null check (live_engine in (2, 3)),
    live_threshold_version integer not null references trips.engine_thresholds(version),
    proposal_version integer not null references trips.rules_proposals(version),
    proposed_engine smallint not null check (proposed_engine in (2, 3)),
    check (until_at > from_at and until_at - from_at <= interval '8 days'),
    unique (id, tenant_id)
);
create index rules_previews_tenant_built on trips.rules_previews(tenant_id, built_at desc);
alter table trips.rules_previews enable row level security;
alter table trips.rules_previews force row level security;

create table trips.rules_preview_trips(
    preview_id uuid not null,
    tenant_id uuid not null,
    vehicle_id uuid not null references fleet.vehicles(id) on delete cascade,
    side text not null check (side in ('built', 'proposed')),
    operating_day date not null,
    started_at timestamptz not null check (isfinite(started_at)),
    ended_at timestamptz check (ended_at is null or ended_at >= started_at),
    start_zone text check (char_length(start_zone) <= 200),
    end_zone text check (char_length(end_zone) <= 200),
    status text not null check (char_length(status) between 1 and 40),
    close_reason text check (char_length(close_reason) <= 200),
    distance_m integer check (distance_m >= 0),
    foreign key (preview_id, tenant_id) references trips.rules_previews(id, tenant_id) on delete cascade
);
create index rules_preview_trips_day on trips.rules_preview_trips(preview_id, vehicle_id, operating_day);
create index rules_preview_trips_vehicle on trips.rules_preview_trips(vehicle_id);
alter table trips.rules_preview_trips enable row level security;
alter table trips.rules_preview_trips force row level security;
