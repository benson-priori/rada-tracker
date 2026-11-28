-- identity.holds_kind: whether a user holds any of the given kinds in identity.user_roles.
-- Callers: procedures only (every gate that used to read the single-valued users.kind).
-- Parameters: p_user, p_kinds (any of owner_user, technician, staff).
-- Raises: nothing.
-- Invariants: read-only; says nothing about the user's status, the caller checks that. plpgsql because billing and
-- core call it and a fresh build creates them before identity (REVIEW.md).
create or replace function identity.holds_kind(p_user uuid, p_kinds text[])
returns boolean
language plpgsql stable
security definer set search_path = pg_catalog, identity
as $$
begin
    return exists (select 1 from identity.user_roles ur where ur.user_id = p_user and ur.kind = any(p_kinds));
end $$;
