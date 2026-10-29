-- identity.phone_change_notice: the number a phone change replaced, so the worker can tell the old number that
-- the account moved. The event identity.phone_changed carries only the last three digits, because the outbox is
-- not a privacy boundary; the full number lives here and is reachable only through this procedure.
-- Callers: rada_worker (driven by the identity.phone_changed event, which carries the user id).
-- Parameters: p_user.
-- Raises: nothing.
-- Invariants: zero rows unless that user has a completed phone change on file. The row survives until the user
-- changes number again, so delivery is at-least-once like every other outbox consumer; a duplicate notice to a
-- number that is no longer the user's is harmless, a missing one is not.
create or replace function identity.phone_change_notice(p_user uuid)
returns table(old_phone text, new_phone text, completed_at timestamptz)
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select c.old_phone, u.phone, c.completed_at
    from identity.phone_changes c
    join identity.users u on u.id = c.user_id
    where c.user_id = p_user and c.completed_at is not null and c.old_phone is not null
$$;
