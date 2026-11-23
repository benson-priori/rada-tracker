-- The SMS that tells a technician the office approved their new phone, so they request a sign-in code on it and know
-- the old one is signed out. Guarded, like the other identity messages. The key lives in rada.adapters.sms.wording,
-- whose catalogue entry lands first; a row without that entry fails the staff wording read.
insert into core.sms_wordings(key, guarded, body) values
    ('identity.phone_approved', true,
     'Rada: the office approved your new phone. Open the Rada app on it and request a sign-in code. Your old phone is signed out.');

insert into core.sms_wording_versions(key, version, body, updated_by, updated_at)
select w.key, w.version, w.body, w.updated_by, w.updated_at from core.sms_wordings w
where w.key = 'identity.phone_approved';
