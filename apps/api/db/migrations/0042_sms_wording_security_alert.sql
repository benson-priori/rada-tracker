-- The security alert SMS (wording approved by the user 2026-10-30): what a super, or a staff member a security
-- alert names, is sent when one is raised. Guarded like the sign-in code, because a planted text here would send
-- staff to a fake panel. The key, its placeholders and the fixed clause live in rada.adapters.sms.wording, which
-- lands its catalogue entry in the same release; a row without that entry fails the staff wording read.
insert into core.sms_wordings(key, guarded, body) values
    ('security.alert', true, 'Rada security alert ({severity}): {rule}. Check the staff panel now.');

insert into core.sms_wording_versions(key, version, body, updated_by, updated_at)
select w.key, w.version, w.body, w.updated_by, w.updated_at from core.sms_wordings w where w.key = 'security.alert';
