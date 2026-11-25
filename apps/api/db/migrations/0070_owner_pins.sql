-- Owner PINs (the user's notes of 2026-11-24): after the first sign-in on a phone the user signs in with a 4-digit
-- PIN, checked by the API against an argon2id hash kept here. One PIN per user, so a reset by SMS code changes it on
-- every phone and signs the others out. wrong counts the tries since the last success or reset, each counted before
-- the API checks it so parallel guesses cannot exceed the limit; locked_until holds the lock the last allowed wrong
-- try sets. The PIN itself is never stored or logged.
create table identity.pins(
    user_id uuid primary key references identity.users(id) on delete cascade,
    pin_hash text not null check (pin_hash ~ '^\$argon2id\$' and length(pin_hash) <= 200),
    wrong smallint not null default 0 check (wrong >= 0),
    locked_until timestamptz,
    set_at timestamptz not null default now()
);

alter table identity.login_events drop constraint login_events_kind_check;
alter table identity.login_events add constraint login_events_kind_check
    check (kind in ('otp_issue', 'otp_verify', 'session_create', 'refresh', 'staff_password', 'staff_totp', 'stepup',
                    'phone_change', 'pin_verify', 'pin_reset'));

-- The sign-in code now lives 10 minutes, and its seed says so. Only an untouched seed changes, together with its
-- first history row; a text staff have saved stays as they wrote it.
update core.sms_wording_versions v
set body = 'Rada code: {code}. It expires in 10 minutes. Never share it with anyone.'
from core.sms_wordings w
where v.key = 'identity.sign_in_code' and v.version = 1 and w.key = v.key and w.version = 1 and w.updated_by is null
  and w.body = 'Rada code: {code}. It expires in 5 minutes. Never share it with anyone.';
update core.sms_wordings w
set body = 'Rada code: {code}. It expires in 10 minutes. Never share it with anyone.'
where w.key = 'identity.sign_in_code' and w.version = 1 and w.updated_by is null
  and w.body = 'Rada code: {code}. It expires in 5 minutes. Never share it with anyone.';
