-- billing.subscription_at: the package a tenant had chosen by an instant (internal).
-- Callers: billing.period_terms, billing.feature_enabled, billing.account_get, billing.job_issue_invoices.
-- Parameters: p_tenant, p_at.
-- Returns: the newest choice made by p_at, or null when the tenant never chose.
-- Invariants: not security definer: reads under the calling procedure's context.
create or replace function billing.subscription_at(p_tenant uuid, p_at timestamptz)
returns text
language sql stable
set search_path = pg_catalog
as $$
    select s.package_code
    from billing.subscriptions s
    where s.tenant_id = p_tenant and s.from_at <= p_at
    order by s.from_at desc
    limit 1
$$;
