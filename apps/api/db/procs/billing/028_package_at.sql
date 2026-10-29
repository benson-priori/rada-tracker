-- billing.package_at: the package a tenant has at an instant (internal).
-- Callers: billing.account_get.
-- Parameters: p_tenant, p_at.
-- Returns: inside a billable period, the package it froze; otherwise (a trial, a skip, or before the first period)
-- the newest choice by p_at, or standard when there is none.
-- Invariants: not security definer.
create or replace function billing.package_at(p_tenant uuid, p_at timestamptz)
returns text
language sql stable
set search_path = pg_catalog
as $$
    select coalesce((select p.package_code
                     from billing.period_at(p_tenant, p_at) x
                     join billing.periods p on p.id = x.period_id
                     where x.kind = 'billable'),
                    billing.subscription_at(p_tenant, p_at),
                    'standard')
$$;
