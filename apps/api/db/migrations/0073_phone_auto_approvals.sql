-- Store review accounts: staff may let one technician's new phones become active without waiting for approval, until
-- a set date. Off unless a row exists; a row past its date has no effect.
create table identity.phone_auto_approvals(
    user_id uuid primary key references identity.users(id),
    until timestamptz not null,
    set_by uuid not null references identity.users(id),
    set_at timestamptz not null default now(),
    check (until > set_at)
);
