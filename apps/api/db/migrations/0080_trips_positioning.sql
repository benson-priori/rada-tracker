-- Positioning runs (yard moves). A version 3 run that outlives the timeout fallback while the vehicle stands parked
-- ended when it stopped. If it never went farther than park_radius_m from the terminus it left, it was a move to
-- where the vehicle parks for the night: a noise run of the new kind 'positioning', never a trip.
--
--  1. park_radius_m on every thresholds version, 0 (off) on every existing row, so a deploy changes no trip; staff
--     turn it on with a new version.
--  2. 'positioning' joins the excursion kinds and the noise visibility kinds, hidden on the platform row like the rest.

alter table trips.engine_thresholds
    add column park_radius_m numeric not null default 0 check (park_radius_m between 0 and 10000);
alter table trips.engine_thresholds alter column park_radius_m drop default;

alter table trips.excursions drop constraint excursions_kind_check;
alter table trips.excursions
    add constraint excursions_kind_check check (kind in ('loop', 'garage', 'car_wash', 'fuel', 'positioning'));

alter table trips.noise_visibility drop constraint noise_visibility_kind_check;
alter table trips.noise_visibility
    add constraint noise_visibility_kind_check check (kind in ('loop', 'garage', 'car_wash', 'fuel', 'positioning'));

-- The policies are applied after the migrations, so on a fresh build this forced table has none yet: the owner
-- seeds the platform row with the force lifted for this one insert.
alter table trips.noise_visibility no force row level security;
insert into trips.noise_visibility(scope, tenant_id, kind, visible) values ('platform', null, 'positioning', false);
alter table trips.noise_visibility force row level security;
