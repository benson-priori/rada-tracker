-- identity.staff_role_of: the staff role of an active user, from identity.user_roles; null when the user does not
-- hold the staff kind, does not exist or is not active.
-- Callers: procedures only (identity.assert_staff, identity.staff_has, tenancy.assert_member,
-- identity.session_get_actor).
-- Parameters: p_user.
-- Raises: nothing.
-- Invariants: read-only; the staff gate, replacing the single-valued users.kind and users.staff_role.
create or replace function identity.staff_role_of(p_user uuid)
returns text
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select ur.role from identity.user_roles ur
    join identity.users u on u.id = ur.user_id
    where ur.user_id = p_user and ur.kind = 'staff' and u.status = 'active'
$$;
