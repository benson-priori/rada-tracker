-- identity.pin_device_refusal: why a device of this user that holds this secret hash may not sign in.
-- Callers: rada_api (mobile OTP sign-in and mobile step-up, only after pin_device_verify said false).
-- Parameters: p_user (the user who proved their phone number or holds the session), p_device_id, p_secret_hash.
-- Raises: nothing.
-- Invariants: 'pending' or 'locked' only to the device's own user holding its own secret; null for an unknown
--   device, another user's device, a wrong hash or an active device, so a device's state is told to no one else.
--   pin_device_verify stays the only gate: this answers which refusal to give, never whether to let in.
create or replace function identity.pin_device_refusal(p_user uuid, p_device_id uuid, p_secret_hash text)
returns text
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select d.status from identity.devices d
    where d.id = p_device_id and d.user_id = p_user and d.secret_hash = p_secret_hash
      and d.status in ('pending', 'locked')
$$;
