-- payments.unmatched_matching: the unmatched payments a search reaches, newest first, so the list and its count cannot
-- disagree (internal).
-- Callers: payments.unmatched_list and payments.unmatched_count, after payments.unmatched_access.
-- Parameters: p_tenant (null means every tenant), p_q (from core.search_term; any part of the M-Pesa code, the account
-- reference or the plate), p_limit and p_offset, null and 0 for every match. They are applied here, not by the caller:
-- the pinned search_path stops the planner inlining this function, so a limit outside it would read every unmatched
-- payment to show one page.
-- Raises: nothing.
-- Invariants: read-only. p_q is compared as literal text, so a % or _ in it matches only itself. The payer's masked
-- number is not searched. The id settles equal payment times, so the order is total and no payment appears on two
-- pages of an unchanged list.
create or replace function payments.unmatched_matching(p_tenant uuid, p_q text, p_limit integer default null,
                                                       p_offset integer default 0)
returns setof payments.payments
language sql stable
set search_path = pg_catalog
as $$
    select p.*
    from payments.payments p
    where p.state = 'unmatched'
      and (p_tenant is null or p.tenant_id = p_tenant)
      and (p_q is null
           or strpos(upper(p.trans_id), p_q) > 0
           or strpos(regexp_replace(upper(p.account_ref), '\s', '', 'g'), p_q) > 0
           or exists (select 1 from fleet.vehicles v
                      where v.id = p.vehicle_id and strpos(replace(v.plate, ' ', ''), p_q) > 0))
    order by p.trans_time desc, p.id
    limit p_limit offset p_offset
$$;
