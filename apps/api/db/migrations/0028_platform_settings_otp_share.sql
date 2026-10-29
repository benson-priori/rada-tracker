-- Two decisions of 2026-10-23. A staff permission of its own, platform_settings, gates the platform's SMS limits
-- and quiet hours, so billing rights no longer reach the switches that can silence every owner's notices. And OTP
-- gets a share of the day's SMS, as notices have: a login flood spread over many numbers can no longer spend the
-- whole day and silence tamper and no-payment notices until 03:00. The share starts at 100, which is off, and
-- alerts.sms_budget_set takes it.
insert into identity.permission_matrix(kind, role, perm)
values ('staff', 'super', 'platform_settings'), ('staff', 'ops', 'platform_settings');

alter table alerts.settings
    add column otp_share_pct integer not null default 100 check (otp_share_pct between 50 and 100);
alter table alerts.settings alter column otp_share_pct drop default;
alter table alerts.sms_days
    add column otp_share_pct integer not null default 100 check (otp_share_pct between 50 and 100);
alter table alerts.sms_days alter column otp_share_pct drop default;
