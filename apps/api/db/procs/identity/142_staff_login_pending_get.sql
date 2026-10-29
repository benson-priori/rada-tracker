-- identity.staff_login_pending_get: peek at a pending staff login without consuming it.
-- Callers: rada_api (the TOTP step peeks first and consumes only after the code is accepted).
-- Parameters: p_token_hash.
-- Raises: nothing.
-- Invariants: null when unknown, expired or malformed.
create or replace function identity.staff_login_pending_get(p_token_hash text)
returns uuid
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select p.user_id from identity.staff_logins_pending p where p.token_hash = p_token_hash and p.expires_at > now()
$$;
