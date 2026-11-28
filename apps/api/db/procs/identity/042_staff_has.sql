-- identity.staff_has: true when the actor is an active staff user whose role holds the permission. Never raises
-- and sets no context; for procedures that branch on a staff permission instead of requiring it.
-- Callers: procedures only.
-- Parameters: p_actor, p_perm.
-- Raises: nothing.
-- Invariants: read-only; staff is the staff kind in identity.user_roles of an active user.
create or replace function identity.staff_has(p_actor uuid, p_perm text)
returns boolean
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select exists (
        select 1 from identity.permission_matrix pm
        where pm.kind = 'staff' and pm.role = identity.staff_role_of(p_actor) and pm.perm = p_perm
    )
$$;
