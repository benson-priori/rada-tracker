-- Proposal 3 tries the three rules 0093 named (the user's yes on the values, 2026-12-11):
--
--  1. A departure whose first checkpoint window ran out is still a trip when it enters another terminus having driven
--     5 km without turning back.
--  2. A stand of 4 hours at a stage that is not a terminus is the vehicle's overnight park, and a run out of it that
--     enters a terminus having driven 3 km is a trip from there.
--  3. A trip that ends parked at the overnight park arrived there.
--
-- The rules in force and the live engine are not touched.

update trips.rules_proposals
   set overrides = overrides || '{"late_arrival_m": 5000, "overnight_park_s": 14400, "overnight_start_m": 3000,
                                  "night_arrival": 1}'::jsonb
 where version = 3;
