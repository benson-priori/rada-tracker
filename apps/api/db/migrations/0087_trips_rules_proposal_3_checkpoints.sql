-- Proposal 3 on checkpoints (the user's "Yes, both fixes", 2026-12-08): of the short trips to and from Kahawa, four
-- drove past a checkpoint with fixes falling just outside its 100 m either side of it, and six came in to the stage by
-- another road than the route's last checkpoint, so each ended short though the vehicle did the run.
--
--  1. A proposal may name `checkpoint_line_s` and `last_checkpoint_on_arrival`.
--  2. Proposal 3 passes a checkpoint when the straight line between two fixes at most 30 s apart comes within the
--     radius of it, and an arrival at the end of a route passes its last checkpoint when nothing else did. The rules
--     in force and the live engine are not touched.

alter table trips.rules_proposals drop constraint rules_proposals_overrides_check;
alter table trips.rules_proposals add constraint rules_proposals_overrides_check check (
    jsonb_typeof(overrides) = 'object'
    and overrides - array['loop_max_m', 'loop_merge_s', 'arrive_min_stay_s', 'arrive_stay_m', 'park_radius_m', 'edge_m',
                          'stage_min_stay_s', 'stage_hop_m', 'stage_queue_ratio', 'stage_turn_m',
                          'checkpoint_line_s', 'last_checkpoint_on_arrival'] = '{}'::jsonb);

update trips.rules_proposals
   set overrides = overrides || '{"checkpoint_line_s": 30, "last_checkpoint_on_arrival": 1}'::jsonb
 where version = 3;
