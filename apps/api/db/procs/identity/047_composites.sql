-- identity.to_user_t, identity.to_device_t: project a users or devices row onto its published composite type
-- (never a hash, secret or counter).
-- Callers: procedures only.
-- Parameters: the row.
-- Raises: nothing.
-- Invariants: pure.
create or replace function identity.to_user_t(u identity.users)
returns identity.user_t
language sql immutable
security invoker set search_path = pg_catalog
as $$
    select (u.id, u.kind, u.phone, u.email, u.name, u.staff_role, u.status, u.cooling_until,
            u.password_hash is not null, u.totp_secret_enc is not null, u.created_at)::identity.user_t
$$;

create or replace function identity.to_device_t(d identity.devices)
returns identity.device_t
language sql immutable
security invoker set search_path = pg_catalog
as $$
    select (d.id, d.user_id, d.name, d.platform, d.status, d.created_at, d.approved_at)::identity.device_t
$$;
