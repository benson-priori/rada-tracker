-- Every SMS Rada sends is staff-editable (the user's decision of 2026-10-29). The key catalogue, the placeholder
-- kinds and limits, the fixed clauses and the seed live in code (rada.adapters.sms.wording), which validates a text
-- before it is stored and sends its own seed when a read fails; these tables hold the text in force and every
-- version before it. A key is added by a migration only, never by staff. guarded marks the keys a phishing or
-- payment-redirect text would be planted in: the sign-in and phone-change codes, the invite, the old-number notice
-- and the five billing messages that carry the M-Pesa payment instruction. Only a trusted account changes one, and
-- a change raises a security alert.
create table core.sms_wordings(
    key text primary key check (key ~ '^[a-z][a-z_]*(\.[a-z][a-z_]*)+$' and length(key) <= 60),
    guarded boolean not null,
    body text not null check (length(body) between 1 and 1000),
    version integer not null default 1 check (version >= 1),
    updated_by uuid references identity.users(id),
    updated_at timestamptz not null default now()
);

create table core.sms_wording_versions(
    key text not null references core.sms_wordings(key),
    version integer not null check (version >= 1),
    body text not null check (length(body) between 1 and 1000),
    updated_by uuid references identity.users(id),
    updated_at timestamptz not null,
    primary key (key, version)
);

insert into core.sms_wordings(key, guarded, body) values
    ('alert.no_payment', false, 'Rada alert: {title}. {body}'),
    ('alert.low_payment', false, 'Rada: {title}. {body}'),
    ('alert.payment_target_missing', false, 'Rada: {title}. {body}'),
    ('install.vehicle_live', false, 'Rada: tracking is live on {plate}. Open the Rada app to see it on the map.'),
    ('billing.invoice_issued', true,
     'Rada: your invoice of {amount_cents} is ready, due on {due_on}. Pay by M-Pesa to paybill {paybill}, account '
     '{account}.'),
    ('billing.invoice_due_soon', true,
     'Rada reminder: {amount_cents} is due on {due_on}. Pay by M-Pesa to paybill {paybill}, account {account}.'),
    ('billing.invoice_due', true,
     'Rada: {amount_cents} is due today, {due_on}. Pay by M-Pesa to paybill {paybill}, account {account}.'),
    ('billing.invoice_overdue', true,
     'Rada: {amount_cents} is due now, unpaid since {due_on}. Pay by M-Pesa to paybill {paybill}, account '
     '{account}. Features drop to Basic on {pause_on}.'),
    ('billing.features_paused', true,
     'Rada: your account is on Basic features until {amount_cents} is paid. Pay by M-Pesa to paybill {paybill}, '
     'account {account}.'),
    ('identity.sign_in_code', true, 'Rada code: {code}. It expires in 5 minutes. Never share it with anyone.'),
    ('identity.phone_change_code', true, 'Rada code: {code}. It expires in 5 minutes. Never share it with anyone.'),
    ('identity.invite', true,
     'Rada: {name} invited you to {fleet} as {role}. Open {link} and sign in with this number. The invite expires '
     'in 3 days.'),
    ('identity.phone_changed', true,
     'Rada: the phone number on your Rada account was changed to a number ending {new_last3}. If you did not do '
     'this, call Rada support at once.');

insert into core.sms_wording_versions(key, version, body, updated_by, updated_at)
select w.key, w.version, w.body, w.updated_by, w.updated_at from core.sms_wordings w;
