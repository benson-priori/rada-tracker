-- alerts.sms_budget_set_v2: staff set the platform's SMS limits.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_budget_cents (1..100000000 a day), p_message_cap (1..1000000 a day), p_tenant_daily_cap
-- (1..1000000 SMS per tenant a day, the default under any tenant override), p_notice_share_pct (10..90, the
-- share of both limits notices may use; the rest, at least a tenth, is kept for OTP), p_otp_share_pct (50..90,
-- the share of both limits OTP may use, so notices keep at least a tenth), p_security_reserve_pct (1..20 and below
-- the notice share: the slice of it only security texts may use).
-- Raises: RD403 from identity.assert_staff; RD400 budget_invalid.
-- Invariants:
--  1. Every limit is required: null is refused, never read as "no limit".
--  2. The change applies to today's meter row at once, not only from the next operating day, so a raise during
--     an incident takes effect now, and a cut stops spending now (open reservations are kept).
--  3. Every notification parked on sms_budget_exceeded is woken (not_before = now) so the backlog drains under the
--     new limits; one that is still over them parks again at its next send.
--  4. Audited with the old and the new values.
create or replace function alerts.sms_budget_set_v2(p_actor uuid, p_budget_cents bigint, p_message_cap integer,
                                                    p_tenant_daily_cap integer, p_notice_share_pct integer,
                                                    p_otp_share_pct integer, p_security_reserve_pct integer)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_old alerts.settings;
    v_day date := core.operating_day(now());
    v_woken integer;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_budget_cents is null or p_budget_cents not between 1 and 100000000
       or p_message_cap is null or p_message_cap not between 1 and 1000000
       or p_tenant_daily_cap is null or p_tenant_daily_cap not between 1 and 1000000
       or p_notice_share_pct is null or p_notice_share_pct not between 10 and 90
       or p_otp_share_pct is null or p_otp_share_pct not between 50 and 90
       or p_security_reserve_pct is null or p_security_reserve_pct not between 1 and 20
       or p_security_reserve_pct >= p_notice_share_pct then
        raise exception 'budget 1..100000000 cents, caps 1..1000000, notice share 10..90, OTP share 50..90, '
                        'security reserve 1..20 and below the notice share, none null'
            using errcode = 'RD400', hint = 'budget_invalid';
    end if;

    select * into v_old from alerts.settings s where s.id for update;
    update alerts.settings s
    set sms_budget_cents = p_budget_cents, sms_message_cap = p_message_cap, tenant_daily_cap = p_tenant_daily_cap,
        notice_share_pct = p_notice_share_pct, otp_share_pct = p_otp_share_pct,
        security_reserve_pct = p_security_reserve_pct, updated_at = now(),
        updated_by = p_actor
    where s.id;
    perform alerts.sms_day_open(v_day);
    update alerts.sms_days d
    set budget_cents = p_budget_cents, message_cap = p_message_cap, notice_share_pct = p_notice_share_pct,
        otp_share_pct = p_otp_share_pct, security_reserve_pct = p_security_reserve_pct, updated_at = now()
    where d.day = v_day;

    update alerts.notifications n
    set not_before = now(), updated_at = now()
    where n.status = 'parked' and n.last_error = 'sms_budget_exceeded' and n.expires_at > now()
      and (n.not_before is null or n.not_before > now());
    get diagnostics v_woken = row_count;

    perform audit.record(p_actor, null, 'alerts.sms_budget_set', jsonb_build_object(
        'old', jsonb_build_object('budget_cents', v_old.sms_budget_cents, 'message_cap', v_old.sms_message_cap,
                                  'tenant_daily_cap', v_old.tenant_daily_cap,
                                  'notice_share_pct', v_old.notice_share_pct, 'otp_share_pct', v_old.otp_share_pct,
                                  'security_reserve_pct', v_old.security_reserve_pct),
        'new', jsonb_build_object('budget_cents', p_budget_cents, 'message_cap', p_message_cap,
                                  'tenant_daily_cap', p_tenant_daily_cap, 'notice_share_pct', p_notice_share_pct,
                                  'otp_share_pct', p_otp_share_pct, 'security_reserve_pct', p_security_reserve_pct),
        'woken', v_woken));
end $$;

-- alerts.sms_budget_set: alerts.sms_budget_set_v2 keeping the security reserve as it is.
-- Callers: rada_api, until the ops CLI moves to alerts.sms_budget_set_v2.
-- Parameters, raises and invariants: alerts.sms_budget_set_v2's; a notice share at or below the reserve is
-- budget_invalid.
drop function if exists alerts.sms_budget_set(uuid, bigint, integer, integer, integer);
create or replace function alerts.sms_budget_set(p_actor uuid, p_budget_cents bigint, p_message_cap integer,
                                                 p_tenant_daily_cap integer, p_notice_share_pct integer,
                                                 p_otp_share_pct integer)
returns void
language sql volatile
security definer set search_path = pg_catalog, alerts
as $$
    select alerts.sms_budget_set_v2(p_actor, p_budget_cents, p_message_cap, p_tenant_daily_cap, p_notice_share_pct,
                                    p_otp_share_pct, (select s.security_reserve_pct from alerts.settings s where s.id))
$$;
