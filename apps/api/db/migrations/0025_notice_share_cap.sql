-- The notice share is at most 90 %, so OTP always keeps at least a tenth of the day's SMS budget and message cap.
-- A share of 100 let an alert storm spend everything a login needs. No environment holds a share above 90; the
-- updates only make the migration safe if one does.
update alerts.settings set notice_share_pct = 90 where notice_share_pct > 90;
update alerts.sms_days set notice_share_pct = 90 where notice_share_pct > 90;
alter table alerts.settings drop constraint settings_notice_share_pct_check,
    add constraint settings_notice_share_pct_check check (notice_share_pct between 10 and 90);
alter table alerts.sms_days drop constraint sms_days_notice_share_pct_check,
    add constraint sms_days_notice_share_pct_check check (notice_share_pct between 10 and 90);
