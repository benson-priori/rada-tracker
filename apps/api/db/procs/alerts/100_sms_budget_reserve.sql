-- alerts.sms_budget_reserve: hold room in today's SMS budget for one OTP or notice before it is sent.
-- Callers: rada_api (OTP, step-up), through the adapters' PgCostMeter. Notices come through
-- alerts.sms_budget_reserve_notice and security texts through alerts.sms_budget_reserve_security, the only reserves
-- rada_worker holds.
-- Parameters: p_key and p_estimate_cents, as alerts.sms_reserve; p_class (otp or notice).
-- Raises: RD400 class_invalid, then key_invalid, estimate_invalid. A refusal is a row, as alerts.sms_reserve returns it.
-- Invariants: security is not a class this entry takes, so the API's role cannot spend the slice of the notice share
-- kept for security texts, whatever it passes. The rules are alerts.sms_reserve's.
create or replace function alerts.sms_budget_reserve(p_key text, p_estimate_cents integer, p_class text)
returns table(allowed boolean, refusal text, spent_cents bigint, messages integer, retry_after integer)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
begin
    if p_class is null or p_class not in ('otp', 'notice') then
        raise exception 'the class is otp or notice' using errcode = 'RD400', hint = 'class_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    return query select r.allowed, r.refusal, r.spent_cents, r.messages, r.retry_after
                 from alerts.sms_reserve(p_key, p_estimate_cents, p_class) r;
end $$;
