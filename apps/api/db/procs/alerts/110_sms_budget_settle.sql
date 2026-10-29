-- alerts.sms_budget_settle: record what a send cost once the provider has answered (or failed to).
-- Callers: rada_api and rada_worker, through PgCostMeter, after every send attempt.
-- Parameters: p_key, p_actual_cents (null or 0..100000; null keeps the estimate for a spent outcome), p_outcome
-- (accepted, rejected, temporary, permanent, indeterminate).
-- Raises: RD400 key_invalid, estimate_invalid, outcome_invalid.
-- Invariants:
--  1. An open reservation is released on the day it was made. For accepted and indeterminate that same day gains
--     coalesce(actual, estimate) and one message: an indeterminate send may have reached the phone, so it counts.
--     An OTP reservation moves OTP's own counters the same way.
--  2. With no reservation, a spent outcome still counts on today's row (coalesce(actual, 0) and one message) and
--     the key is recorded settled. Under-counting would let the budget never trip; over-counting only refuses
--     early.
--  3. A settled key is a no-op, so a settle retried after a lost connection is not a second message.
--  4. Same-key calls serialise on the advisory lock alerts.sms_budget_reserve takes.
create or replace function alerts.sms_budget_settle(p_key text, p_actual_cents integer, p_outcome text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_r alerts.sms_reservations;
    v_day date := core.operating_day(now());
    v_spent boolean;
    v_otp boolean;
    v_cents bigint;
begin
    if p_key is null or p_key !~ '^[A-Za-z0-9:_.-]{1,128}$' then
        raise exception 'the key is 1..128 characters from A-Z a-z 0-9 : _ . -'
            using errcode = 'RD400', hint = 'key_invalid';
    end if;
    if p_actual_cents is not null and p_actual_cents not between 0 and 100000 then
        raise exception 'the actual cost is null or 0..100000 cents' using errcode = 'RD400', hint = 'estimate_invalid';
    end if;
    if p_outcome is null or p_outcome not in ('accepted', 'rejected', 'temporary', 'permanent', 'indeterminate') then
        raise exception 'the outcome is accepted, rejected, temporary, permanent or indeterminate'
            using errcode = 'RD400', hint = 'outcome_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    perform pg_advisory_xact_lock(hashtextextended('alerts.sms:' || p_key, 0));
    v_spent := p_outcome in ('accepted', 'indeterminate');

    select * into v_r from alerts.sms_reservations r where r.key = p_key for update;
    if found and v_r.status = 'settled' then
        return;
    end if;
    if found then
        v_otp := v_r.class = 'otp';
        v_cents := case when v_spent then coalesce(p_actual_cents, v_r.estimate_cents) else 0 end;
        update alerts.sms_days d
        set reserved_cents = d.reserved_cents - v_r.estimate_cents,
            reserved_count = d.reserved_count - 1,
            spent_cents = d.spent_cents + v_cents,
            messages = d.messages + case when v_spent then 1 else 0 end,
            otp_reserved_cents = d.otp_reserved_cents - case when v_otp then v_r.estimate_cents else 0 end,
            otp_reserved_count = d.otp_reserved_count - case when v_otp then 1 else 0 end,
            otp_spent_cents = d.otp_spent_cents + case when v_otp then v_cents else 0 end,
            otp_messages = d.otp_messages + case when v_otp and v_spent then 1 else 0 end,
            updated_at = now()
        where d.day = v_r.day;
        update alerts.sms_reservations r
        set status = 'settled', outcome = p_outcome, actual_cents = p_actual_cents, settled_at = now()
        where r.key = p_key;
        return;
    end if;

    if v_spent then
        perform alerts.sms_day_open(v_day);
        update alerts.sms_days d
        set spent_cents = d.spent_cents + coalesce(p_actual_cents, 0), messages = d.messages + 1, updated_at = now()
        where d.day = v_day;
    end if;
    insert into alerts.sms_reservations(key, day, estimate_cents, status, outcome, actual_cents, settled_at)
    values (p_key, v_day, 0, 'settled', p_outcome, p_actual_cents, now());
end $$;
