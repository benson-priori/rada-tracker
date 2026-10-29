-- identity.hash_ok, identity.phone_ok, identity.email_ok: pure input checks shared by the identity and tenancy
-- procedures (a hash is 64 lower-case hex chars; a phone is +254 and 9 digits; an email is lower-case with one @).
-- Callers: procedures only.
-- Parameters: the value to check.
-- Raises: nothing.
-- Invariants: pure, no table access.
create or replace function identity.hash_ok(p_hash text)
returns boolean
language sql immutable
security invoker set search_path = pg_catalog
as $$
    select p_hash ~ '^[0-9a-f]{64}$'
$$;

create or replace function identity.phone_ok(p_phone text)
returns boolean
language sql immutable
security invoker set search_path = pg_catalog
as $$
    select p_phone ~ '^[+]254[0-9]{9}$'
$$;

create or replace function identity.email_ok(p_email text)
returns boolean
language sql immutable
security invoker set search_path = pg_catalog
as $$
    select p_email ~ '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$' and p_email = lower(p_email) and length(p_email) <= 254
$$;
