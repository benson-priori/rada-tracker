-- A zone set may hold several termini (the user's decision 2026-10-30, on adapters-3's Z6 finding). A two-ended
-- route marks both of its stages main, so the run out and the run back both close as done, not as short turns.
-- fleet.zone_set_publish still refuses a set with no main zone.
drop index fleet.zones_one_main;
