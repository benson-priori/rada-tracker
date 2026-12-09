-- Proposal 3 on turns near a terminus (the user's "Both fixes", 2026-12-09): a vehicle that drives to the edge of a far
-- terminus without entering its circle, then turns for home, ran one trip out and back, which closed as one long run.
-- When the trip turns for home by the stage turn distance with its farthest point within 700 m of a terminus other than
-- its origin, it arrived there when it got farthest, and the vehicle departs from there.
--
--  1. A proposal may name `turn_reach_m`.
--  2. Proposal 3 splits a run at a turn within 700 m of a terminus. The rules in force and the live engine are not
--     touched.

alter table trips.rules_proposals drop constraint rules_proposals_overrides_check;
alter table trips.rules_proposals add constraint rules_proposals_overrides_check check (
    jsonb_typeof(overrides) = 'object'
    and overrides - array['loop_max_m', 'loop_merge_s', 'arrive_min_stay_s', 'arrive_stay_m', 'park_radius_m', 'edge_m',
                          'stage_min_stay_s', 'stage_hop_m', 'stage_queue_ratio', 'stage_turn_m',
                          'checkpoint_line_s', 'last_checkpoint_on_arrival', 'return_complete_m',
                          'detour_ratio', 'turn_reach_m'] = '{}'::jsonb);

update trips.rules_proposals
   set overrides = overrides || '{"turn_reach_m": 700}'::jsonb
 where version = 3;
