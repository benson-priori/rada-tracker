-- The staff step-up code SMS (security's ask 2026-10-30): its own key, so a step-up code is no longer sent under the
-- sign-in key and each can be told apart in the history and the delivery reports. The body is the sign-in seed word
-- for word, so the user has nothing new to approve. Guarded like every code-bearing wording. The key and its
-- placeholder live in rada.adapters.sms.wording, whose catalogue entry lands first; a row without that entry fails
-- the staff wording read.
insert into core.sms_wordings(key, guarded, body) values
    ('identity.step_up_code', true, 'Rada code: {code}. It expires in 5 minutes. Never share it with anyone.');

insert into core.sms_wording_versions(key, version, body, updated_by, updated_at)
select w.key, w.version, w.body, w.updated_by, w.updated_at from core.sms_wordings w where w.key = 'identity.step_up_code';
