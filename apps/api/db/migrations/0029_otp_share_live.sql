-- The OTP share goes live at 80 % of the day's SMS cents and messages (user decision 2026-10-23), now that every
-- caller passes it, and both tables hold it to 50..90 so notices always keep a tenth. Only the 100 that migration
-- 0028 seeded is moved; no environment kept SMS history before then, so the updated days are test days.
update alerts.settings set otp_share_pct = 80 where otp_share_pct = 100;
update alerts.sms_days set otp_share_pct = 80 where otp_share_pct = 100;
alter table alerts.settings drop constraint settings_otp_share_pct_check,
    add constraint settings_otp_share_pct_check check (otp_share_pct between 50 and 90);
alter table alerts.sms_days drop constraint sms_days_otp_share_pct_check,
    add constraint sms_days_otp_share_pct_check check (otp_share_pct between 50 and 90);
