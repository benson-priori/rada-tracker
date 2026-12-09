-- Staff set their own first password from an emailed link (the user's "Yes, build it", 2026-12-09). A staff user
-- added in the office had no password until someone ran `radactl staff password` on the host, and on 2026-12-09 one
-- had waited two weeks for it.
--
-- A link is single use, short lived and good only while the account still has no password. The table keeps the
-- sha256 of the token, never the token. At most one link per user is open at a time: issuing a new one voids the
-- last. A merged-away or deleted user takes its links with it; a link outlives the staff user who sent it.
create table identity.staff_password_links(
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references identity.users(id) on delete cascade,
    token_hash text not null unique check (token_hash ~ '^[0-9a-f]{64}$'),
    issued_by uuid references identity.users(id) on delete set null,
    created_at timestamptz not null default now(),
    expires_at timestamptz not null,
    used_at timestamptz,
    voided_at timestamptz,
    check (expires_at > created_at),
    check (used_at is null or voided_at is null)
);

create unique index staff_password_links_one_open on identity.staff_password_links(user_id)
    where used_at is null and voided_at is null;
