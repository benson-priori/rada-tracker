-- identity.staff_password_only: whether a staff user signs in by password alone, without the TOTP step.
-- Callers: rada_api, after identity.staff_password_verify_end accepted the password.
-- Parameters: p_user.
-- Raises: nothing.
-- Invariants: false for anything but an active staff user that holds a password.
create or replace function identity.staff_password_only(p_user uuid)
returns boolean
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select coalesce((select u.password_only from identity.users u
                     where u.id = p_user and identity.holds_kind(u.id, array['staff']) and u.status = 'active' and u.password_hash is not null),
                    false)
$$;
