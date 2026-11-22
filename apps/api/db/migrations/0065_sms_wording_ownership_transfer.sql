-- The ownership-transfer SMS wordings: the offer to the incoming owner, the notice to the owner's own phone when a
-- transfer is started, and the completion notice sent to both parties. Guarded, like the invite, because they
-- carry a sign-in link and name a fleet. The keys and placeholders live in rada.adapters.sms.wording, whose
-- catalogue entries land first; a row without that entry fails the staff wording read.
insert into core.sms_wordings(key, guarded, body) values
    ('tenancy.transfer_offer', true,
     'Rada: {name} wants to hand the fleet {fleet} to you. Sign in at {link} to accept. The Rada office will call you to confirm.'),
    ('tenancy.transfer_started_owner', true,
     'Rada: you started handing the fleet {fleet} to a new owner. If this wasn''t you, call the Rada office now.'),
    ('tenancy.ownership_transferred', true,
     'Rada: ownership of the fleet {fleet} has moved to {new_owner}.');

insert into core.sms_wording_versions(key, version, body, updated_by, updated_at)
select w.key, w.version, w.body, w.updated_by, w.updated_at from core.sms_wordings w
where w.key in ('tenancy.transfer_offer', 'tenancy.transfer_started_owner', 'tenancy.ownership_transferred');
