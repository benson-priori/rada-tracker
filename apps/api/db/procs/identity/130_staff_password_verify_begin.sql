-- identity.staff_password_verify_begin: the stored password hash of an active staff user, for the app to verify
-- off the event loop; zero rows for anything else so the app runs its dummy verify.
-- Callers: rada_api.
-- Parameters: p_email (compared lower-cased), p_ip (unused here; the app's rate class keys on it).
-- Raises: nothing.
-- Invariants: locked_until is returned only while the lock is active.
create or replace function identity.staff_password_verify_begin(p_email text, p_ip text)
returns table(user_id uuid, password_hash text, locked_until timestamptz)
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select u.id, u.password_hash, case when u.staff_locked_until > now() then u.staff_locked_until end
    from identity.users u
    where u.email = lower(p_email) and identity.holds_kind(u.id, array['staff']) and u.status = 'active' and u.password_hash is not null
$$;
