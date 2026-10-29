-- billing.is_upgrade: whether a package chosen over a billable tail period is an upgrade on a day, which a mark acts
-- on by cutting the tail (3.6, L2); anything else waits for the next period start (L3).
-- Callers: billing.change_applies_on (at the choice), billing.cut_due (again at the mark).
-- Parameters: p_tenant, p_tail (the period ending at the account's next start), p_package (the package chosen),
-- p_on (the mark).
-- Returns: true when the tail is billable, the package's rank is strictly above the tail's, and the package's daily
-- price for the tenant at p_on is at least the tail's frozen one; false otherwise, and when any is null or unknown.
-- Invariants:
--  1. The price is billing.terms_for's, the function that prices the period the cut opens, so a tenant price or
--     terms below the tail never pass as an upgrade, and a cut never credits a day at more than the new period bills
--     one.
--  2. Rank is fixed at the table, and the price is compared cross-multiplied in bigint (price times days overflows
--     integer).
create or replace function billing.is_upgrade(p_tenant uuid, p_tail billing.periods, p_package text, p_on date)
returns boolean
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_terms record;
begin
    if p_tail.kind is distinct from 'billable' or p_package is null or p_on is null
       or not coalesce((select t.rank from billing.packages t where t.code = p_package)
                       > (select f.rank from billing.packages f where f.code = p_tail.package_code), false) then
        return false;
    end if;
    select * into v_terms from billing.terms_for(p_tenant, p_package, p_on);
    return coalesce(v_terms.package_code = p_package
                    and v_terms.unit_price_cents::bigint * p_tail.period_days
                        >= p_tail.unit_price_cents::bigint * v_terms.period_days, false);
end $$;
