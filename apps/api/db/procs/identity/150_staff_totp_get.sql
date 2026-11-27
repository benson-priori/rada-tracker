-- identity.staff_totp_get: the encrypted TOTP secret and last accepted counter of an active staff user.
-- Callers: rada_api (decrypts with RADA_TOTP_KEY).
-- Parameters: p_user.
-- Raises: nothing.
-- Invariants: zero rows when the user has no secret or is not an active staff user.
create or replace function identity.staff_totp_get(p_user uuid)
returns table(secret_enc bytea, last_counter bigint)
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select u.totp_secret_enc, u.totp_last_counter from identity.users u
    where u.id = p_user and identity.holds_kind(u.id, array['staff']) and u.status = 'active' and u.totp_secret_enc is not null
$$;
