-- An arrival needs a stay. Entering a terminus zone closes the open trip at once, even at 60 km/h, so every drive
-- through a highway jam spot that nightly learning made a terminus cuts a trip into 2 to 3 km pieces. With a stay
-- required, entering a terminus only makes the arrival pending: it counts once the vehicle's fixes in the zone have
-- stayed within arrive_stay_m of the latest for arrive_min_stay_s, and a vehicle that leaves without such a stay
-- passed through. A confirmed arrival still closes the trip at the entry, with the trip's figures then.
--
-- Two thresholds beside the others, so the same table still explains every trip:
--  - arrive_min_stay_s, how long the stay must last; 0 arrives on entry, as before this migration.
--  - arrive_stay_m, how far the fixes of a stay may lie from the latest (queue creep, GPS jitter).
--
-- Every version, version 1 included, is given 0 and 50, so the stay is off until a staff super sets a new version:
-- this migration changes no trip. The 12-day replay behind the rule used 45 s and 50 m; the 60-day replay recommends
-- switching it on at 60 s and 50 m.

alter table trips.engine_thresholds
    add column arrive_min_stay_s integer not null default 0 check (arrive_min_stay_s between 0 and 300),
    add column arrive_stay_m numeric not null default 50 check (arrive_stay_m between 10 and 150);
alter table trips.engine_thresholds alter column arrive_min_stay_s drop default;
alter table trips.engine_thresholds alter column arrive_stay_m drop default;
