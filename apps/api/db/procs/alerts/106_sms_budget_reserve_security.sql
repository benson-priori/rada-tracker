-- alerts.sms_budget_reserve_security: alerts.sms_reserve with the class fixed to security.
-- Callers: rada_worker only, for the warning to an old number and a security alert, through the adapters' PgCostMeter.
-- Parameters: p_key and p_estimate_cents, as alerts.sms_reserve.
-- Raises: RD400 key_invalid, estimate_invalid. A refusal is a row, as alerts.sms_reserve returns it; past the notice
-- share it is notice_share, as a notice's.
-- Invariants: a security text may use the whole notice share, the reserve included, and never OTP's share. The API's
-- role holds no grant on this entry, so nothing a caller of the API starts (an OTP, an invite) can spend the reserve.
create or replace function alerts.sms_budget_reserve_security(p_key text, p_estimate_cents integer)
returns table(allowed boolean, refusal text, spent_cents bigint, messages integer, retry_after integer)
language sql volatile
security definer set search_path = pg_catalog, alerts
as $$
    select r.allowed, r.refusal, r.spent_cents, r.messages, r.retry_after
    from alerts.sms_reserve(p_key, p_estimate_cents, 'security') r
$$;
