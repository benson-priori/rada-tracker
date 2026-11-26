-- Email-side OTP state for owner/technician sign-in and staff login email OTP verification.
-- Replaces SMS OTP and authenticator-app (TOTP) dependencies with email-delivered 6-digit OTPs.
create table identity.email_otp_state(
    email text primary key
        check (email = lower(email) and email ~ '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$' and length(email) <= 254),
    code_hash text check (code_hash ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz,
    wrong integer not null default 0 check (wrong >= 0),
    locked_until timestamptz,
    updated_at timestamptz not null default now()
);

alter table identity.staff_logins_pending
    add column code_hash text check (code_hash ~ '^[0-9a-f]{64}$'),
    add column wrong integer not null default 0 check (wrong >= 0);
