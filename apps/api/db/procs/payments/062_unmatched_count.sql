-- payments.unmatched_count: how many unmatched payments a search reaches, so a screen can offer every page of the list.
-- Callers: rada_api.
-- Parameters: p_actor, p_tenant (null means every tenant), p_q: as payments.unmatched_list.
-- Raises: as payments.unmatched_access, and RD400 filter_invalid.
-- Invariants: read-only, and the same refusal as the list, so the number says nothing to anyone the list refuses.
create or replace function payments.unmatched_count(p_actor uuid, p_tenant uuid default null, p_q text default null)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
begin
    perform payments.unmatched_access(p_actor, p_tenant);

    return (select count(*) from payments.unmatched_matching(p_tenant, core.search_term(p_q, 32)));
end $$;
