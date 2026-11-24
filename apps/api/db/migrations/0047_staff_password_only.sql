-- Password-only sign-in for chosen staff (the user, 2026-10-31: a non-developer super who cannot be asked for an
-- authenticator code). When true, a correct password signs the staff user in without the TOTP step. Only
-- identity.staff_password_only_set changes it, and no process role may call that, so only the host's admin connection
-- (psql as postgres, by server root) can switch it. Step-up on the office side still needs TOTP.
alter table identity.users
    add column password_only boolean not null default false,
    add constraint users_password_only_staff check (not password_only or kind = 'staff');
