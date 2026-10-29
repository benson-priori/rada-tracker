-- identity.staff_has: true when the actor is an active staff user whose role holds the permission. Never raises
-- and sets no context; for procedures that branch on a staff permission instead of requiring it.
-- Callers: procedures only.
-- Parameters: p_actor, p_perm.
-- Raises: nothing.
-- Invariants: read-only.
create or replace function identity.staff_has(p_actor uuid, p_perm text)
returns boolean
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select exists (
        select 1 from identity.users u
        join identity.permission_matrix pm on pm.kind = 'staff' and pm.role = u.staff_role
        where u.id = p_actor and u.kind = 'staff' and u.status = 'active' and pm.perm = p_perm
    )
$$;
