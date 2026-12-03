-- Named stages: the names passengers use for a stage, which no dataset holds (research 2026-12-03, items 4 and 5).
-- The user reversed the 2026-11-04 "no owner naming" decision on 2026-12-03: owners suggest a name for a place their
-- vehicles use, and staff approve it before any other fleet sees it; staff also enter names collected from customers.
-- fleet.named_stages is platform data, like the stage catalogue it ranks ahead of: one place (centre and radius) with
-- the name passengers say and up to ten other names (aliases), optionally tied to the catalogue stop it was seeded
-- from. It is never deleted, only retired, and every change appends a row to fleet.named_stage_versions, so the
-- history of a name is a read, not an audit search. fleet.stage_suggestions is a fleet's own data (tenant RLS): what
-- an owner or manager suggested for one of the fleet's published zones and what staff decided. A suggestion keeps
-- the zone's name and centre as they were, because zone ids change with every published version.
-- fleet.stage_name_settings holds the staff-set rules with the seeds the research recommended.
create table fleet.stage_name_settings(
    id boolean primary key default true check (id),
    candidates_within_m integer not null default 400 check (candidates_within_m between 50 and 2000),
    radius_default_m integer not null default 100 check (radius_default_m between 20 and 500),
    updated_by uuid references identity.users(id),
    updated_at timestamptz not null default now()
);
insert into fleet.stage_name_settings default values;

create table fleet.named_stages(
    id uuid primary key default gen_random_uuid(),
    name text not null check (char_length(name) between 1 and 60
                              and name !~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]'),
    aliases text[] not null default '{}' check (cardinality(aliases) <= 10
        and array_to_string(aliases, '|') !~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]'),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    radius_m integer not null check (radius_m between 20 and 500),
    source text not null check (source in ('customer', 'owner', 'catalogue')),
    catalogue text,
    stop_id text,
    status text not null default 'active' check (status in ('active', 'retired')),
    version integer not null default 1 check (version >= 1),
    created_by uuid not null references identity.users(id),
    created_at timestamptz not null default now(),
    updated_by uuid not null references identity.users(id),
    updated_at timestamptz not null default now(),
    check ((catalogue is null) = (stop_id is null)),
    check (not (lat = 0 and lon = 0)),
    foreign key (catalogue, stop_id) references fleet.stage_stops(catalogue, stop_id)
);
create index named_stages_active_lat on fleet.named_stages(lat, lon) where status = 'active';

create table fleet.stage_suggestions(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    zone_id uuid references fleet.zones(id) on delete set null,
    zone_name text not null check (char_length(zone_name) between 1 and 60),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    name text not null check (char_length(name) between 1 and 60
                              and name !~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]'),
    note text check (char_length(note) between 1 and 300
                     and note !~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]'),
    status text not null default 'open' check (status in ('open', 'approved', 'rejected', 'withdrawn')),
    suggested_by uuid not null references identity.users(id),
    suggested_at timestamptz not null default now(),
    decided_by uuid references identity.users(id),
    decided_at timestamptz,
    decision_note text check (char_length(decision_note) between 1 and 300
                              and decision_note !~ '[\x01-\x1f\x7f-\x9f\x061c\x200b-\x200f\x2028-\x202e\x2060-\x2069\xfeff]'),
    stage_id uuid references fleet.named_stages(id),
    check ((status = 'open') = (decided_at is null)),
    check ((status = 'open') = (decided_by is null)),
    check ((status = 'approved') = (stage_id is not null)),
    check (status <> 'rejected' or decision_note is not null),
    check (decided_at is null or decided_at >= suggested_at)
);
create index stage_suggestions_queue on fleet.stage_suggestions(status, suggested_at, id);
create index stage_suggestions_by_tenant on fleet.stage_suggestions(tenant_id, suggested_at desc, id);
create index stage_suggestions_by_stage on fleet.stage_suggestions(stage_id) where stage_id is not null;
alter table fleet.stage_suggestions enable row level security;
alter table fleet.stage_suggestions force row level security;

create table fleet.named_stage_versions(
    stage_id uuid not null references fleet.named_stages(id),
    version integer not null check (version >= 1),
    change text not null check (change in ('created', 'edited', 'approved', 'retired', 'restored')),
    name text not null,
    aliases text[] not null,
    lat double precision not null,
    lon double precision not null,
    radius_m integer not null,
    status text not null,
    reason text check (char_length(reason) between 1 and 300),
    suggestion_id uuid references fleet.stage_suggestions(id),
    changed_by uuid not null references identity.users(id),
    changed_at timestamptz not null default now(),
    primary key (stage_id, version),
    check ((change = 'approved') = (suggestion_id is not null))
);
