-- Sprint L: the movements that are not trips. A matatu that leaves its terminus, goes round the block for a spot and
-- comes back is noise, not a trip; so is a run to the garage, the car wash or the pump. Engine version 3 recognises
-- them, records each as an excursion with its kind and how many loops it made, and never pays, judges or learns from
-- one. The owner sees them only when the platform, their fleet's setting or they themselves say so.
--
-- Five changes:
--  1. trips.excursions carries the kind of noise and the loop count. The default kind is loop, because that is what
--     engine version 2's excursions already were, so every stored row keeps its meaning.
--  2. A zone carries what it is. A terminus and a stage are where money is made; a night spot, a garage, a car wash
--     and a pump are not, and the engine ends a run that enters one as that kind of noise. Existing main zones are
--     termini and the rest are stages, which is what the engine assumed before this.
--  3. The loop thresholds, beside version 2's, so the same table still explains every trip: loop_max_m is how far a
--     run may get from its origin and still be a loop, loop_merge_s how soon the next loop from the same zone merges
--     into the last instead of starting a new run.
--  4. Engine version 3 is chosen per tenant, and no tenant is on it: trips.tenant_engine starts empty and
--     trips.engine_version_for answers 2 until a staff super switches one, so a deploy cannot turn it on by itself.
--  5. Noise visibility: a platform default per kind, a per-fleet value the staff may set, and the owner's own
--     override, resolved owner > fleet > platform > hidden. The seed hides every kind. Display only: nothing here
--     decides what is a trip.

alter table trips.excursions
    add column kind text not null default 'loop' check (kind in ('loop', 'garage', 'car_wash', 'fuel')),
    add column loops integer not null default 1 check (loops between 1 and 500);

alter table fleet.zones
    add column kind text not null default 'stage'
        check (kind in ('terminus', 'stage', 'night', 'garage', 'car_wash', 'fuel'));
update fleet.zones set kind = 'terminus' where main;
alter table fleet.auto_zones
    add column kind text not null default 'stage'
        check (kind in ('terminus', 'stage', 'night', 'garage', 'car_wash', 'fuel'));
update fleet.auto_zones set kind = 'terminus' where main;

alter table trips.engine_thresholds
    add column loop_max_m numeric not null default 1500 check (loop_max_m between 100 and 20000),
    add column loop_merge_s integer not null default 900 check (loop_merge_s between 0 and 7200);
alter table trips.engine_thresholds alter column loop_max_m drop default;
alter table trips.engine_thresholds alter column loop_merge_s drop default;

-- Which engine a tenant's trips are built by. A tenant with no row is on version 2, so the table starts empty and
-- version 3 is off everywhere until someone switches a tenant over and watches it.
create table trips.tenant_engine(
    tenant_id uuid primary key references tenancy.tenants(id),
    engine_version integer not null check (engine_version in (2, 3)),
    updated_at timestamptz not null default now(),
    updated_by uuid references identity.users(id)
);
alter table trips.tenant_engine enable row level security;
alter table trips.tenant_engine force row level security;

-- Who may see each kind of noise run. One row per layer and kind: the platform's default (tenant_id null, set by
-- staff), a fleet's value (set by staff for one tenant) and the owner's own override. A missing row at a layer
-- falls through to the next, and nothing at all is hidden.
create table trips.noise_visibility(
    scope text not null check (scope in ('platform', 'fleet', 'owner')),
    tenant_id uuid references tenancy.tenants(id),
    kind text not null check (kind in ('loop', 'garage', 'car_wash', 'fuel')),
    visible boolean not null,
    updated_at timestamptz not null default now(),
    updated_by uuid references identity.users(id),
    constraint noise_visibility_platform_is_global check ((scope = 'platform') = (tenant_id is null))
);
create unique index noise_visibility_platform_kind on trips.noise_visibility(kind) where scope = 'platform';
create unique index noise_visibility_tenant_kind on trips.noise_visibility(scope, tenant_id, kind)
    where tenant_id is not null;

insert into trips.noise_visibility(scope, tenant_id, kind, visible)
select 'platform', null, k, false from unnest(array['loop', 'garage', 'car_wash', 'fuel']) k;
alter table trips.noise_visibility enable row level security;
alter table trips.noise_visibility force row level security;

-- The geocoder now names service places, so the place cache (0031) must be able to hold their kinds; without this a
-- fuel station or a car wash is refused as place_invalid and the fleet never learns what the place is.
alter table fleet.place_cache drop constraint place_cache_kind_check;
alter table fleet.place_cache
    add constraint place_cache_kind_check check (kind in ('stage', 'road', 'suburb', 'town', 'poi', 'area',
                                                          'fuel', 'car_wash', 'garage', 'unknown'));
