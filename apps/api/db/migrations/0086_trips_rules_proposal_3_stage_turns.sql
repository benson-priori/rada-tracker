-- Proposal 3 at a stage (the user's "Yes, build both", 2026-12-06): a matatu that crept up the Odeon queue a few
-- metres at a time never stood within 50 m for 5 minutes, and one that stood at Westlands and left on a road running
-- sideways to home never got 50 m nearer home while inside the circle, so both trips ran on and timed out.
--
--  1. A proposal may name `stage_queue_ratio` and `stage_turn_m`.
--  2. Proposal 3 counts 5 minutes in a stage, driving at least 1.5 times the straight line, as a stay, and a trip that
--     stood a minute in a stage arrives there when it turns for home within 1.5 km of it. The rules in force and the
--     live engine are not touched.

alter table trips.rules_proposals drop constraint rules_proposals_overrides_check;
alter table trips.rules_proposals add constraint rules_proposals_overrides_check check (
    jsonb_typeof(overrides) = 'object'
    and overrides - array['loop_max_m', 'loop_merge_s', 'arrive_min_stay_s', 'arrive_stay_m', 'park_radius_m', 'edge_m',
                          'stage_min_stay_s', 'stage_hop_m', 'stage_queue_ratio', 'stage_turn_m'] = '{}'::jsonb);

update trips.rules_proposals
   set overrides = overrides || '{"stage_queue_ratio": 1.5, "stage_turn_m": 1500}'::jsonb
 where version = 3;
