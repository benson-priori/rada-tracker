-- Proposal 3 on runs by another road (the user's "Yes", 2026-12-09): a vehicle that reaches the far terminus but leaves
-- the learned road for part of the way misses checkpoints and was short. When it travelled at least the route's span
-- (first checkpoint to last) and at most twice it, it did the run by another road, so the trip is done. Its checkpoint
-- marks stay, so the map still shows which it missed; a run much longer than the route, such as a hire, stays short.
--
--  1. A proposal may name `detour_ratio`.
--  2. Proposal 3 counts a run of up to twice the route's span as done. The rules in force and the live engine are not
--     touched.

alter table trips.rules_proposals drop constraint rules_proposals_overrides_check;
alter table trips.rules_proposals add constraint rules_proposals_overrides_check check (
    jsonb_typeof(overrides) = 'object'
    and overrides - array['loop_max_m', 'loop_merge_s', 'arrive_min_stay_s', 'arrive_stay_m', 'park_radius_m', 'edge_m',
                          'stage_min_stay_s', 'stage_hop_m', 'stage_queue_ratio', 'stage_turn_m',
                          'checkpoint_line_s', 'last_checkpoint_on_arrival', 'return_complete_m',
                          'detour_ratio'] = '{}'::jsonb);

update trips.rules_proposals
   set overrides = overrides || '{"detour_ratio": 2.0}'::jsonb
 where version = 3;
