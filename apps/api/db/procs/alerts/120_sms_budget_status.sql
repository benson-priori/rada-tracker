-- alerts.sms_budget_status: one operating day's SMS meter, today by default.
-- Callers: rada_api and rada_worker (PgCostMeter.healthcheck, metrics).
-- Parameters: p_day (null for today's operating day).
-- Raises: nothing.
-- Invariants: read-only; a day with no traffic reads as zeros against the limits in alerts.settings. The otp_*
-- columns are OTP's own share of the totals; notice use is each total minus its OTP part, so ops can page on the
-- share of the day OTP has taken; otp_share_pct is the most of either that OTP may use.
drop function if exists alerts.sms_budget_status(date);
create or replace function alerts.sms_budget_status(p_day date default null)
returns table(day date, budget_cents bigint, message_cap integer, spent_cents bigint, messages integer,
              reserved_cents bigint, reserved_count integer, refused integer, notice_share_pct integer,
              otp_spent_cents bigint, otp_messages integer, otp_reserved_cents bigint, otp_reserved_count integer,
              otp_share_pct integer)
language sql stable
security definer set search_path = pg_catalog, alerts
as $$
    select x.day,
           coalesce(d.budget_cents, s.sms_budget_cents),
           coalesce(d.message_cap, s.sms_message_cap),
           coalesce(d.spent_cents, 0),
           coalesce(d.messages, 0),
           coalesce(d.reserved_cents, 0),
           coalesce(d.reserved_count, 0),
           coalesce(d.refused, 0),
           coalesce(d.notice_share_pct, s.notice_share_pct),
           coalesce(d.otp_spent_cents, 0),
           coalesce(d.otp_messages, 0),
           coalesce(d.otp_reserved_cents, 0),
           coalesce(d.otp_reserved_count, 0),
           coalesce(d.otp_share_pct, s.otp_share_pct)
    from (select coalesce(p_day, core.operating_day(now())) as day) x
    cross join alerts.settings s
    left join alerts.sms_days d on d.day = x.day
$$;
