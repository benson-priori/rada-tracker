-- Keep a completed phone change instead of deleting it, and keep the number it replaced, so the notice to the
-- old number does not have to travel through core.events. The outbox is read by the worker and is not a privacy
-- boundary (security review 2026-10-16, finding 3), while this row is reachable only through a procedure.
-- The primary key stays user_id: identity.phone_change_begin overwrites the previous row, so a user has at most
-- one phone change on file, which is the one that may still need a notice.
alter table identity.phone_changes
    add column old_phone text check (old_phone ~ '^[+]254[0-9]{9}$'),
    add column completed_at timestamptz,
    alter column code_hash drop not null;
create index phone_changes_pending_notice on identity.phone_changes(completed_at) where completed_at is not null;
