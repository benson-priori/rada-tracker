-- Three more rules a proposal may try (the user's "Yes, both" and "Overnight-start rule", 2026-12-10):
--
--  1. `late_arrival_m`: a departure dropped as noise because its first checkpoint window ran out is still a trip when it
--     reaches another terminus without going back, a gap in its fixes, or the fallback running out.
--  2. `overnight_park_s` and `overnight_start_m`: a run out of the place the vehicle parked overnight, a stage that is
--     not a terminus, that reaches a terminus is a trip from that place.
--  3. `night_arrival`: a trip that ends parked where the vehicle last parked overnight arrived there.
--
-- Only the names are allowed here. Proposal 3, the rules in force and the live engine are not touched.

alter table trips.rules_proposals drop constraint rules_proposals_overrides_check;
alter table trips.rules_proposals add constraint rules_proposals_overrides_check check (
    jsonb_typeof(overrides) = 'object'
    and overrides - array['loop_max_m', 'loop_merge_s', 'arrive_min_stay_s', 'arrive_stay_m', 'park_radius_m', 'edge_m',
                          'stage_min_stay_s', 'stage_hop_m', 'stage_queue_ratio', 'stage_turn_m',
                          'checkpoint_line_s', 'last_checkpoint_on_arrival', 'return_complete_m',
                          'detour_ratio', 'turn_reach_m', 'late_arrival_m', 'overnight_park_s',
                          'overnight_start_m', 'night_arrival'] = '{}'::jsonb);
