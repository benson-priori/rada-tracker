-- Sprint N: a route's usual trip. The learning job works out, per route and time-of-day band, how long a trip on it
-- usually takes and how far it usually goes (the 25th, 50th and 75th percentiles), so the owner sees a trip beside
-- what is normal for that route at that hour.
--
-- Three changes:
--  1. The bands and the minimum sample are engine thresholds, versioned with the rest so a published norm can be
--     explained: norm_band_hours lists each band's start hour (Nairobi, strictly ascending, the last band wrapping
--     past midnight to the first) and norm_min_trips is how many trips a band needs before the owner is shown it.
--  2. trips.route_norms holds the latest norms per tenant, keyed by the route key, never by a zone route id, since
--     those change on every publish. The worker replaces a tenant's rows in one call.
--  3. RLS on the new table like every tenant table (policies/trips.sql).

-- A band list: one to eight start hours, each 0 to 23, strictly ascending.
create function trips.band_hours_ok(p_hours smallint[]) returns boolean
language sql immutable parallel safe
set search_path = pg_catalog
as $$
    select cardinality(p_hours) between 1 and 8
       and array_ndims(p_hours) = 1
       and not exists (select 1 from unnest(p_hours) h(v) where v is null or v not between 0 and 23)
       and p_hours = array(select distinct v from unnest(p_hours) h(v) order by v)
$$;

alter table trips.engine_thresholds
    add column norm_band_hours smallint[] not null default '{5,10,16,20}' check (trips.band_hours_ok(norm_band_hours)),
    add column norm_min_trips integer not null default 5 check (norm_min_trips between 1 and 1000);
alter table trips.engine_thresholds alter column norm_band_hours drop default;
alter table trips.engine_thresholds alter column norm_min_trips drop default;

create table trips.route_norms(
    tenant_id uuid not null references tenancy.tenants(id),
    route_key text not null check (route_key ~ '^[a-z0-9-]{1,60}$'),
    band smallint not null check (band between 0 and 23),
    trips integer not null check (trips >= 1),
    duration_p25_s integer not null check (duration_p25_s between 0 and 604800),
    duration_p50_s integer not null check (duration_p50_s between 0 and 604800),
    duration_p75_s integer not null check (duration_p75_s between 0 and 604800),
    distance_p25_m integer not null check (distance_p25_m between 0 and 2000000),
    distance_p50_m integer not null check (distance_p50_m between 0 and 2000000),
    distance_p75_m integer not null check (distance_p75_m between 0 and 2000000),
    distance_source text not null check (distance_source in ('odometer', 'gps')),
    computed_at timestamptz not null default now(),
    primary key (tenant_id, route_key, band),
    constraint route_norms_duration_ordered check (duration_p25_s <= duration_p50_s and duration_p50_s <= duration_p75_s),
    constraint route_norms_distance_ordered check (distance_p25_m <= distance_p50_m and distance_p50_m <= distance_p75_m)
);
alter table trips.route_norms enable row level security;
alter table trips.route_norms force row level security;
