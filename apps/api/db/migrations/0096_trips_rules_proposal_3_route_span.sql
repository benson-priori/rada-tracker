-- Proposal 3 tries the rule 0095 named: a route more than 3 times the straight line between its ends does not judge
-- an arrival. Of the 14 routes learned by 2026-12-11 two wind that far, both learned from runs that went far out
-- and back between two town stages; the next is 1.5 times.
--
-- The rules in force and the live engine are not touched.

update trips.rules_proposals
   set overrides = overrides || '{"route_span_ratio": 3}'::jsonb
 where version = 3;
