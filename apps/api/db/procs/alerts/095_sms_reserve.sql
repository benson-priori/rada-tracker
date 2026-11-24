-- alerts.sms_reserve: hold room in today's SMS budget for one message of a class its caller fixes, before it is sent.
-- Internal: the class is trusted, so no role may call this. alerts.sms_budget_reserve (otp or notice),
-- alerts.sms_budget_reserve_notice and alerts.sms_budget_reserve_security are its only callers.
-- Parameters: p_key (the send's idempotency key), p_estimate_cents (0..100000), p_class (otp, notice or security).
-- Raises: RD400 key_invalid, estimate_invalid. Never raises for an exhausted budget: a refusal is a row with
-- allowed = false, refusal budget, message_cap, notice_share or otp_share (in that order) and retry_after the whole
-- seconds to the next 03:00 Nairobi, at least 1. retry_after is null when allowed.
-- Invariants:
--  1. Same-key calls serialise on a transaction advisory lock, so a key holds at most one open reservation.
--  2. A key whose reservation is open is a no-op, allowed; a settled key is a new attempt and reserves again.
--  3. Every other call decides under today's row lock: spent + reserved + estimate within the budget, and
--     messages + open reservations + 1 within the message cap. A notice must also keep non-OTP use within
--     notice_share_pct less security_reserve_pct of each, and a security text within notice_share_pct of each
--     (integer floor), so the rest is kept for OTP and an alert storm can neither lock anyone out of login nor hold
--     a security text. Non-OTP use is the day's total minus OTP's, so an OTP burst does not stop notices before the
--     budget itself is spent, and spend with no class counts against notices, never against OTP's share. The
--     shares are read from the same locked row as the totals, so two sends at once cannot both pass at the edge.
--     An OTP must keep OTP's own use within otp_share_pct of each, so a login flood cannot silence every notice for
--     the day; at 100 the share adds nothing to the budget and the cap.
--  4. A refusal reserves nothing and counts one on the day's refused total.
create or replace function alerts.sms_reserve(p_key text, p_estimate_cents integer, p_class text)
returns table(allowed boolean, refusal text, spent_cents bigint, messages integer, retry_after integer)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_day date := core.operating_day(now());
    v_status text;
    v_d alerts.sms_days;
    v_total bigint;
    v_count integer;
    v_otp boolean := p_class = 'otp';
    v_share integer;
    v_refusal text;
begin
    if p_key is null or p_key !~ '^[A-Za-z0-9:_.-]{1,128}$' then
        raise exception 'the key is 1..128 characters from A-Z a-z 0-9 : _ . -'
            using errcode = 'RD400', hint = 'key_invalid';
    end if;
    if p_estimate_cents is null or p_estimate_cents not between 0 and 100000 then
        raise exception 'the estimate is 0..100000 cents' using errcode = 'RD400', hint = 'estimate_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    perform pg_advisory_xact_lock(hashtextextended('alerts.sms:' || p_key, 0));
    perform alerts.sms_day_open(v_day);

    select r.status into v_status from alerts.sms_reservations r where r.key = p_key for update;
    if v_status = 'open' then
        return query select true, null::text, d.spent_cents, d.messages, null::integer
                     from alerts.sms_days d where d.day = v_day;
        return;
    end if;

    select * into v_d from alerts.sms_days d where d.day = v_day for update;
    v_total := v_d.spent_cents + v_d.reserved_cents + p_estimate_cents;
    v_count := v_d.messages + v_d.reserved_count + 1;
    v_share := v_d.notice_share_pct - case when p_class = 'notice' then v_d.security_reserve_pct else 0 end;
    v_refusal := case
        when v_total > v_d.budget_cents then 'budget'
        when v_count > v_d.message_cap then 'message_cap'
        when not v_otp
             and (v_total - v_d.otp_spent_cents - v_d.otp_reserved_cents > v_d.budget_cents * v_share / 100
                  or v_count - v_d.otp_messages - v_d.otp_reserved_count > v_d.message_cap * v_share / 100)
             then 'notice_share'
        when v_otp
             and (v_d.otp_spent_cents + v_d.otp_reserved_cents + p_estimate_cents
                     > v_d.budget_cents * v_d.otp_share_pct / 100
                  or v_d.otp_messages + v_d.otp_reserved_count + 1 > v_d.message_cap * v_d.otp_share_pct / 100)
             then 'otp_share'
    end;
    if v_refusal is not null then
        update alerts.sms_days d set refused = d.refused + 1, updated_at = now() where d.day = v_day;
        return query select false, v_refusal, v_d.spent_cents, v_d.messages,
                            greatest(1, ceil(extract(epoch from alerts.next_opday_start(now()) - now())))::integer;
        return;
    end if;

    update alerts.sms_days d
    set reserved_cents = d.reserved_cents + p_estimate_cents, reserved_count = d.reserved_count + 1,
        otp_reserved_cents = d.otp_reserved_cents + case when v_otp then p_estimate_cents else 0 end,
        otp_reserved_count = d.otp_reserved_count + case when v_otp then 1 else 0 end,
        updated_at = now()
    where d.day = v_day;
    insert into alerts.sms_reservations as r (key, day, class, estimate_cents, status, reserved_at)
    values (p_key, v_day, p_class, p_estimate_cents, 'open', now())
    on conflict (key) do update
        set day = excluded.day, class = excluded.class, estimate_cents = excluded.estimate_cents, status = 'open',
            outcome = null, actual_cents = null, reserved_at = excluded.reserved_at, settled_at = null;
    return query select true, null::text, v_d.spent_cents, v_d.messages, null::integer;
end $$;
