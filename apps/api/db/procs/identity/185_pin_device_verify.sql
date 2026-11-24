-- identity.pin_device_verify: is this the user's own active device, holding this secret hash.
-- Callers: rada_api (mobile OTP sign-in, PIN reset and mobile step-up).
-- Parameters: p_user (the user who proved their phone number or holds the session), p_device_id, p_secret_hash.
-- Raises: nothing.
-- Invariants: false for an unknown, pending or locked device, another user's device or a wrong hash.
drop function if exists identity.pin_device_verify(uuid, text);
create or replace function identity.pin_device_verify(p_user uuid, p_device_id uuid, p_secret_hash text)
returns boolean
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select exists (select 1 from identity.devices d
                   where d.id = p_device_id and d.user_id = p_user and d.status = 'active'
                     and d.secret_hash = p_secret_hash)
$$;
