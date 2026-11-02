-- alerts.sms_budget_reserve_notice: alerts.sms_reserve with the class fixed to notice.
-- Callers: rada_worker and rada_api, for every notice, through the adapters' PgCostMeter.
-- Parameters: p_key and p_estimate_cents, as alerts.sms_reserve.
-- Raises: RD400 key_invalid, estimate_invalid. A refusal is a row, as alerts.sms_reserve returns it.
-- Invariants: the caller cannot choose the class, so a role holding only this entry cannot spend the share of the
-- budget kept for OTP or the slice of the notice share kept for security texts, whatever it passes.
create or replace function alerts.sms_budget_reserve_notice(p_key text, p_estimate_cents integer)
returns table(allowed boolean, refusal text, spent_cents bigint, messages integer, retry_after integer)
language sql volatile
security definer set search_path = pg_catalog, alerts
as $$
    select r.allowed, r.refusal, r.spent_cents, r.messages, r.retry_after
    from alerts.sms_reserve(p_key, p_estimate_cents, 'notice') r
$$;
