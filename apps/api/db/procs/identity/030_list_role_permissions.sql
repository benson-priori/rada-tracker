-- identity.list_role_permissions: the seeded permission matrix, so the app's policy test can assert it equals
-- rada.identity.policy.seed_rows().
-- Callers: rada_api.
-- Parameters: none.
-- Raises: nothing.
-- Invariants: read-only; the matrix changes only by migration.
create or replace function identity.list_role_permissions()
returns table(kind text, role text, permission text)
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select pm.kind, pm.role, pm.perm from identity.permission_matrix pm order by pm.kind, pm.role, pm.perm
$$;
