-- billing.owed_by: what a tenant owes on its open invoices due on or before a day (internal).
-- Callers: billing.job_invoice_reminders (a step's amount and the pause's), billing.job_issue_invoices (the issued
-- notice's amount).
-- Parameters: p_tenant, p_day.
-- Returns the outstanding total in cents, 0 when nothing open is due by that day.
-- Invariants: not security definer: reads under the calling procedure's context. Every billing notice's amount_cents
-- is this sum at its own day (section 9), so paying the amount an SMS names clears everything due by then.
create or replace function billing.owed_by(p_tenant uuid, p_day date)
returns bigint
language sql stable
set search_path = pg_catalog
as $$
    select coalesce(sum(i.total_cents - i.credited_cents - i.paid_cents), 0)::bigint
    from billing.invoices i
    where i.tenant_id = p_tenant and i.status = 'open' and i.due_on <= p_day
$$;
