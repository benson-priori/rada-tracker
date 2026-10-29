-- billing.step_at: the instant an invoice's reminder step falls due (internal).
-- Callers: billing.account_settle, billing.job_invoice_reminders.
-- Parameters: p_due_on and p_clock_on (the invoice's), p_step (a day in reminder_days).
-- Returns: reminder_at Nairobi on the step's day: a step up to 0 counts from the due date, a later one from the clock
-- day, so an invoice issued late never reminds an owner of days already gone.
-- Invariants: not security definer.
create or replace function billing.step_at(p_due_on date, p_clock_on date, p_step integer)
returns timestamptz
language sql stable
set search_path = pg_catalog
as $$
    select billing.day_start(case when p_step <= 0 then p_due_on else p_clock_on end + p_step)
           + s.reminder_at::interval
    from billing.settings s
$$;
