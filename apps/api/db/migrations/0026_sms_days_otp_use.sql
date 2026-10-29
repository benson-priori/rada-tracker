-- The day's meter counts OTP's own use, so the notice share can be held to what notices spend rather than to the
-- day's total. Before, an OTP burst past the share stopped every notice although notices had sent nothing. Notice
-- use is the total minus OTP, so spend settled with no reservation (no class) counts against notices and never eats
-- the share kept for OTP. Days already open are counted from their reservations by the rules settle applies.
alter table alerts.sms_days
    add column otp_spent_cents bigint not null default 0 check (otp_spent_cents >= 0),
    add column otp_messages integer not null default 0 check (otp_messages >= 0),
    add column otp_reserved_cents bigint not null default 0 check (otp_reserved_cents >= 0),
    add column otp_reserved_count integer not null default 0 check (otp_reserved_count >= 0);

update alerts.sms_days d
set otp_spent_cents = x.spent_cents, otp_messages = x.messages, otp_reserved_cents = x.reserved_cents,
    otp_reserved_count = x.reserved_count
from (select r.day,
             coalesce(sum(coalesce(r.actual_cents, r.estimate_cents))
                      filter (where r.status = 'settled' and r.outcome in ('accepted', 'indeterminate')), 0) as spent_cents,
             count(*) filter (where r.status = 'settled' and r.outcome in ('accepted', 'indeterminate'))::integer as messages,
             coalesce(sum(r.estimate_cents) filter (where r.status = 'open'), 0) as reserved_cents,
             count(*) filter (where r.status = 'open')::integer as reserved_count
      from alerts.sms_reservations r
      where r.class = 'otp'
      group by r.day) x
where x.day = d.day;

alter table alerts.sms_days add constraint sms_days_otp_within_total
    check (otp_spent_cents <= spent_cents and otp_messages <= messages and otp_reserved_cents <= reserved_cents
           and otp_reserved_count <= reserved_count);
