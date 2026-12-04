-- A trip arrives only where the vehicle turns back or waits (the user's "Yes, build it", 2026-12-04): a turn point on
-- a through route (Mirema, Githurai 44, Roysambu) cannot be a terminus under a 60 s stay, because a matatu that drops
-- off there for a minute or two and carries on would have its trip cut. Ten days of fixes showed through stops there
-- under 5 minutes and turns that are either U-turns (arrived by the turn back, 0080's rule) or waits of 20 minutes
-- and more. Proposal 2 waits 5 minutes, and marks those turn points as termini for its own replay only.
--
--  1. trips.rules_proposal_termini: the zones a proposal treats as termini for one fleet, on top of the fleet's
--     published zones. Tenant data, written by operations for a proposal under review; the zones in force are not
--     touched, so the rules in force and the live engine never see these rows.
--  2. Proposal 2: proposal 1 with a 5-minute stay.

create table trips.rules_proposal_termini(
    proposal_version integer not null references trips.rules_proposals(version),
    tenant_id uuid not null references tenancy.tenants(id),
    name text not null check (char_length(btrim(name)) between 1 and 200),
    lat double precision not null check (lat between -90 and 90),
    lon double precision not null check (lon between -180 and 180),
    radius_m integer not null check (radius_m between 25 and 2000),
    kind text not null check (kind in ('terminus', 'stage')),
    created_at timestamptz not null default now(),
    primary key (proposal_version, tenant_id, name)
);

alter table trips.rules_proposal_termini enable row level security;
alter table trips.rules_proposal_termini force row level security;

insert into trips.rules_proposals(version, engine_version, overrides, note) values
    (2, 3, '{"arrive_min_stay_s": 300, "arrive_stay_m": 50, "park_radius_m": 4000, "edge_m": 150}',
     'Engine 3; a trip arrives where the vehicle turns back, or after 5 minutes standing within 50 m of a terminus or '
     'its 150 m edge, so a drop-off on the way through does not end it; the proposal''s own termini for a fleet '
     'count on its side only; a run that stays within 4 km of where it left is a yard move, not a trip');
