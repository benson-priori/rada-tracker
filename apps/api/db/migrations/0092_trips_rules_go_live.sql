-- A proposal goes live for one fleet from a chosen day (the user's "Yes, build it", 2026-12-09): once the client
-- approves proposal 3, one staff command names the day, and from the start of that operating day the fleet's trips are
-- built by the proposal's rules and termini, the same ones the rules preview replays. Days before it keep the trips
-- the rules in force built.
--
--  1. trips.rules_adoptions: append-only history of which rules build a fleet's trips from when. A row with no
--     proposal returns the fleet to the rules in force. The deploy adds no row, so nothing changes until staff act.
--  2. Proposal 3 completes a run of 15 km or more back to the end it left from (returned_to_origin, no reasons), which
--     the trips table refused for engine 3. Engine 2 keeps its rule that a Completed trip arrived.

create table trips.rules_adoptions(
    id bigint generated always as identity primary key,
    tenant_id uuid not null references tenancy.tenants(id),
    proposal_version integer references trips.rules_proposals(version),
    live_from timestamptz not null check ((live_from at time zone 'UTC')::time = time '00:00'),
    set_by uuid not null references identity.users(id),
    set_at timestamptz not null default now()
);
create index rules_adoptions_in_force on trips.rules_adoptions(tenant_id, live_from desc, id desc);

alter table trips.rules_adoptions enable row level security;
alter table trips.rules_adoptions force row level security;

alter table trips.trips drop constraint trips_status_says_why;
alter table trips.trips
    add constraint trips_status_says_why check (
        engine_version not in (2, 3) or status = 'live' or close_reason = 'stale'
        or (status = 'done' and close_reason = 'arrived')
        or (engine_version = 3 and status = 'done' and close_reason = 'returned_to_origin' and reasons = '{}')
        or (status = 'short'
            and case when close_reason = 'arrived' then reasons <> '{}' else close_reason = any (reasons) end));
