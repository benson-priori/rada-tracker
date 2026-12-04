-- Proposal 3 (the user's "Yes, build it", 2026-12-04): proposal 2's 5-minute stay missed short stands at town
-- termini: a matatu that stood 2 to 4 minutes at Odeon, Kencom or Waiyaki Way had arrived, yet its trip ran on and
-- timed out. And it counted the 1.3 km move from Githurai 44 up to Mirema as a trip, when the vehicle only moved up to
-- load. Proposal 3 waits 5 minutes at a stage only and 1 minute anywhere else, and a run from one stage to another
-- that never got 3 km from where it left is a positioning run, its trip starting where the vehicle loaded.
--
--  1. A proposal may name `stage_min_stay_s` and `stage_hop_m`.
--  2. Proposal 3: proposal 1 with the stage stay and the stage hop. As the newest, it is the one the preview replays;
--     the rules in force and the live engine are not touched.
--  3. Its termini are proposal 2's, for every fleet that has them.

alter table trips.rules_proposals drop constraint rules_proposals_overrides_check;
alter table trips.rules_proposals add constraint rules_proposals_overrides_check check (
    jsonb_typeof(overrides) = 'object'
    and overrides - array['loop_max_m', 'loop_merge_s', 'arrive_min_stay_s', 'arrive_stay_m', 'park_radius_m', 'edge_m',
                          'stage_min_stay_s', 'stage_hop_m'] = '{}'::jsonb);

insert into trips.rules_proposals(version, engine_version, overrides, note) values
    (3, 3, '{"arrive_min_stay_s": 60, "stage_min_stay_s": 300, "stage_hop_m": 3000, "arrive_stay_m": 50,
             "park_radius_m": 4000, "edge_m": 150}',
     'Engine 3; a trip arrives where the vehicle turns back, or after standing within 50 m of a terminus or its 150 m '
     'edge, 5 minutes at a stage and 1 minute anywhere else, so a drop-off at a stage on the way through does not end '
     'it; a run from one stage to another that stays within 3 km of where it left is the vehicle moving up to load, '
     'not a trip; the proposal''s own termini for a fleet count on its side only; a run that stays within 4 km of '
     'where it left is a yard move, not a trip');

insert into trips.rules_proposal_termini(proposal_version, tenant_id, name, lat, lon, radius_m, kind)
select 3, t.tenant_id, t.name, t.lat, t.lon, t.radius_m, t.kind
from trips.rules_proposal_termini t
where t.proposal_version = 2;
