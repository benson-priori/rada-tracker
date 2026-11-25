-- identity.pin_status: whether a user has a PIN, for their own signed-in app to choose between creating one and not.
-- Callers: rada_api.
-- Parameters: p_user (the session's user).
-- Raises: nothing.
-- Invariants: answers only set or not; never the hash, the tries or the lock.
create or replace function identity.pin_status(p_user uuid)
returns boolean
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select exists (select 1 from identity.pins p where p.user_id = p_user)
$$;
