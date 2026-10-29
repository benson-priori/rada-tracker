-- identity.pin_device_verify: does an active device hold this secret hash.
-- Callers: rada_api (mobile OTP sign-in and mobile step-up).
-- Parameters: p_device_id, p_secret_hash.
-- Raises: nothing.
-- Invariants: false for an unknown, pending or locked device or a wrong hash.
create or replace function identity.pin_device_verify(p_device_id uuid, p_secret_hash text)
returns boolean
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select exists (select 1 from identity.devices d
                   where d.id = p_device_id and d.status = 'active' and d.secret_hash = p_secret_hash)
$$;
