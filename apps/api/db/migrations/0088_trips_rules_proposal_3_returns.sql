-- Proposal 3 on returns (the user's "Yes", 2026-12-08): a vehicle that drives more than about 15 km and comes back to
-- the stage it left did a run, so the trip is done, not short. It keeps `returned_to_origin` as its reason, so route
-- learning and route norms, which read only arrivals, never take a stage back to itself as a route.
--
--  1. A proposal may name `return_complete_m`.
--  2. Proposal 3 counts a return of 15 km travelled or more as done. The rules in force and the live engine are not
--     touched.

alter table trips.rules_proposals drop constraint rules_proposals_overrides_check;
alter table trips.rules_proposals add constraint rules_proposals_overrides_check check (
    jsonb_typeof(overrides) = 'object'
    and overrides - array['loop_max_m', 'loop_merge_s', 'arrive_min_stay_s', 'arrive_stay_m', 'park_radius_m', 'edge_m',
                          'stage_min_stay_s', 'stage_hop_m', 'stage_queue_ratio', 'stage_turn_m',
                          'checkpoint_line_s', 'last_checkpoint_on_arrival', 'return_complete_m'] = '{}'::jsonb);

update trips.rules_proposals
   set overrides = overrides || '{"return_complete_m": 15000}'::jsonb
 where version = 3;
