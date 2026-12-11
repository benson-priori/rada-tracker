-- One more rule a proposal may try (the user's yes to the route fix for the town-to-Waiyaki-Way trips, 2026-12-11):
--
--  `route_span_ratio`: a learned route whose span is more than this many times the straight line between the centres
--  of its ends was learned from a run the long way round, and does not judge an arrival straight between them.
--
-- Only the name is allowed here. Proposal 3, the rules in force and the live engine are not touched.

alter table trips.rules_proposals drop constraint rules_proposals_overrides_check;
alter table trips.rules_proposals add constraint rules_proposals_overrides_check check (
    jsonb_typeof(overrides) = 'object'
    and overrides - array['loop_max_m', 'loop_merge_s', 'arrive_min_stay_s', 'arrive_stay_m', 'park_radius_m', 'edge_m',
                          'stage_min_stay_s', 'stage_hop_m', 'stage_queue_ratio', 'stage_turn_m',
                          'checkpoint_line_s', 'last_checkpoint_on_arrival', 'return_complete_m',
                          'detour_ratio', 'turn_reach_m', 'late_arrival_m', 'overnight_park_s',
                          'overnight_start_m', 'night_arrival', 'route_span_ratio'] = '{}'::jsonb);
