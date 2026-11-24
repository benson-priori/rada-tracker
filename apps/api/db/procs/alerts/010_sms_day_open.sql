-- alerts.sms_day_open: create a day's SMS meter row on first use, copying the limits from alerts.settings, so a
-- day's limits are fixed when it opens and change only through alerts.sms_budget_set_v2
-- (or alerts.sms_budget_set). Internal.
create or replace function alerts.sms_day_open(p_day date) returns void
language sql volatile
security definer set search_path = pg_catalog, alerts
as $$
    insert into alerts.sms_days(day, budget_cents, message_cap, notice_share_pct, otp_share_pct, security_reserve_pct)
    select p_day, s.sms_budget_cents, s.sms_message_cap, s.notice_share_pct, s.otp_share_pct, s.security_reserve_pct
    from alerts.settings s
    on conflict (day) do nothing
$$;
