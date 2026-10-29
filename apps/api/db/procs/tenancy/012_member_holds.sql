-- tenancy.member_holds: whether a membership that tenancy.assert_member returned also holds a permission (internal).
-- Callers: procedures only, after tenancy.assert_member, for a property gate (columns shown or nulled) or a second
-- permission that refuses with the procedure's own error.
-- Parameters: p_m (the membership from tenancy.assert_member, never one the caller built), p_perm
-- (identity.permission_matrix.perm).
-- Raises: nothing; a null membership, an unknown permission or a role without it is false.
-- Invariants: the same matrix rows assert_member reads: kind support_grant for a staff actor under a support
-- grant, owner_user for every member role. Not security definer: it reads under the calling procedure.
create or replace function tenancy.member_holds(p_m tenancy.membership_t, p_perm text)
returns boolean
language sql stable
set search_path = pg_catalog
as $$
    select exists (select 1 from identity.permission_matrix pm
                   where pm.kind = case when (p_m).role = 'support_grant' then 'support_grant' else 'owner_user' end
                     and pm.role = (p_m).role and pm.perm = p_perm)
$$;
