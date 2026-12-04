-- Proposal 3's termini (fix, 2026-12-04): 0084 copied proposal 2's termini to proposal 3 as rada_owner, which forced
-- row level security holds to tenant_rows like any other role, and with neither app.tenant_id nor app.bypass_rls set
-- it saw no fleet's rows, so it copied none. A copy that reads every fleet's rows says so, for this transaction only.
-- A fleet that already has a proposal 3 terminus of the same name keeps it, so the copy can run where the rows were
-- put back by hand.

select set_config('app.bypass_rls', 'on', true);

insert into trips.rules_proposal_termini(proposal_version, tenant_id, name, lat, lon, radius_m, kind)
select 3, t.tenant_id, t.name, t.lat, t.lon, t.radius_m, t.kind
from trips.rules_proposal_termini t
where t.proposal_version = 2
on conflict (proposal_version, tenant_id, name) do nothing;

select set_config('app.bypass_rls', '', true);
