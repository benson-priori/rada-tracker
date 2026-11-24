-- The tracker-silent alert's SMS (trips-engineer-3's spec gap, 2026-11-02): the same shape as the other alert keys,
-- not guarded, since it carries no code and no payment instruction. The key and its placeholders live in
-- rada.adapters.sms.wording, whose catalogue entry lands first; a row without that entry fails the staff wording
-- read.
insert into core.sms_wordings(key, guarded, body) values
    ('alert.tracker_silent', false, 'Rada: {title}. {body}');

insert into core.sms_wording_versions(key, version, body, updated_by, updated_at)
select w.key, w.version, w.body, w.updated_by, w.updated_at from core.sms_wordings w where w.key = 'alert.tracker_silent';
