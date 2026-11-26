-- Account deletion requests: an owner app or Fundi user asks for their account to be deleted, and staff complete or
-- decline it within 30 days. One open request per person; the row stays after the erasure as the record that it was
-- asked for and what was decided.
create table identity.deletion_requests(
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references identity.users(id),
    status text not null default 'open' check (status in ('open', 'completed', 'declined')),
    reason text check (length(reason) between 1 and 200),
    requested_at timestamptz not null default now(),
    due_by timestamptz not null,
    decided_at timestamptz,
    decided_by uuid references identity.users(id),
    decline_reason text check (length(decline_reason) between 1 and 200),
    check (due_by > requested_at),
    check ((status = 'open') = (decided_at is null)),
    check ((status = 'open') = (decided_by is null)),
    check ((status = 'declined') = (decline_reason is not null))
);
create unique index deletion_requests_one_open on identity.deletion_requests(user_id) where status = 'open';
create index deletion_requests_queue on identity.deletion_requests(requested_at, id) where status = 'open';
