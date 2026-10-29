-- billing.pause_at: the instant an open invoice's pause falls due (internal).
-- Callers: billing.account_settle, billing.job_invoice_reminders, billing.job_invariants.
-- Parameters: p_clock_on (the invoice's clock day).
-- Returns: reminder_at Nairobi on day clock_on + pause_after_days, as the settings stand. The pause itself applies
-- only once this is 30 minutes past and intake has caught up past it.
-- Invariants: not security definer.
create or replace function billing.pause_at(p_clock_on date)
returns timestamptz
language sql stable
set search_path = pg_catalog
as $$
    select billing.day_start(p_clock_on + s.pause_after_days) + s.reminder_at::interval from billing.settings s
$$;
