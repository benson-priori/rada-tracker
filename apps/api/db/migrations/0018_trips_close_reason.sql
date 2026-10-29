-- Why a trip ended, stored on the trip. The engine already knows it (arrived, short_turn, turned_back, long_stop,
-- gap) and the stale job adds its own (stale). Expected takings count only trips a passenger paid for end to end,
-- and reports and alerts can tell a turn-back from an arrival without parsing the route key.
alter table trips.trips add column close_reason text
    check (close_reason in ('arrived', 'short_turn', 'turned_back', 'long_stop', 'gap', 'stale'));
alter table trips.trips add constraint trips_live_has_no_reason check (status <> 'live' or close_reason is null);
