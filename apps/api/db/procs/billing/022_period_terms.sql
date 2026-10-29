-- billing.period_terms: the terms a period starting on a day would freeze (internal).
-- Callers: billing.lines_for, billing.job_issue_invoices, billing.account_get, billing.change_applies_on.
-- Parameters: p_tenant, p_b (the period's first day; the choice and the terms are read as at its 00:00 Nairobi).
-- Returns: billing.terms_for of the newest choice by then, otherwise of basic.
-- Invariants: not security definer; reads under the calling procedure's context.
create or replace function billing.period_terms(p_tenant uuid, p_b date)
returns table(package_code text, unit_price_cents integer, period_days integer, due_days integer, mark_days integer,
              features text[])
language plpgsql stable
set search_path = pg_catalog
as $$
begin
    return query
    select * from billing.terms_for(p_tenant,
                                    coalesce(billing.subscription_at(p_tenant, billing.day_start(p_b)), 'basic'), p_b);
end $$;
