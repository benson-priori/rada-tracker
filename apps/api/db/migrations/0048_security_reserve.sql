-- The security reserve: a slice of the notice share that a notice may not use and a security text (the warning to an
-- old number, a security alert) may, so an owner-alert storm cannot hold the warning to the next operating day. Both
-- are measured on the day's non-OTP use, so OTP's reserve is untouched. Fixed per day when the day opens, like the
-- shares; 5 to start. The bounds sit here as well as in alerts.sms_budget_set_v2, so no path can store a reserve that
-- leaves notices no share of their own.
alter table alerts.settings
    add column security_reserve_pct integer not null default 5,
    add constraint settings_security_reserve_pct_check
        check (security_reserve_pct between 1 and 20 and security_reserve_pct < notice_share_pct);
alter table alerts.sms_days
    add column security_reserve_pct integer not null default 5,
    add constraint sms_days_security_reserve_pct_check
        check (security_reserve_pct between 1 and 20 and security_reserve_pct < notice_share_pct);
alter table alerts.sms_reservations drop constraint sms_reservations_class_check,
    add constraint sms_reservations_class_check check (class in ('otp', 'notice', 'security'));
