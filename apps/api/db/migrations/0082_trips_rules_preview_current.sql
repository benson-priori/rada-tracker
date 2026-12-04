-- The rules preview compares like with like (the user's "Yes, after compact", 2026-12-04): the trips as built were
-- judged on the zones of their own day, so a week that spans a zone change made the proposal look as if it did what
-- the zone change did. A preview now also replays the rules in force on the same zones as the proposal, and the page
-- compares those two.
--
--  1. trips.rules_preview_trips.side gains `current`, the rules in force replayed on the preview's zone set.
--  2. trips.rules_preview_trips.zone_set_version: the zone set a trip was judged on, so the page can say that a day's
--     trips as built came from an older one.
--  3. trips.rules_previews.compares_current: true for a preview that replayed the rules in force. The reads show only
--     those, and the worker treats a fleet with none as due, so the previews built before this wait out the
--     keep-seven rule unread and the next build replaces them without deleting anything.

alter table trips.rules_preview_trips drop constraint rules_preview_trips_side_check;
alter table trips.rules_preview_trips add constraint rules_preview_trips_side_check
    check (side in ('built', 'current', 'proposed'));
alter table trips.rules_preview_trips add column zone_set_version integer;

alter table trips.rules_previews add column compares_current boolean not null default false;
