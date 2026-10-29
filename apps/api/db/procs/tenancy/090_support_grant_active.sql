-- tenancy.support_grant_active: does this tenant currently allow support reads.
-- Callers: rada_api (staff path).
-- Parameters: p_staff (fleet_view_granted), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied.
-- Invariants: zero rows when no grant is active; read-only.
create or replace function tenancy.support_grant_active(p_staff uuid, p_tenant uuid)
returns table(grant_id uuid, until timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
begin
    perform identity.assert_staff(p_staff, 'fleet_view_granted');
    return query
        select g.id, g.until from tenancy.support_grants g
        where g.tenant_id = p_tenant and g.ended_at is null and g.until > now();
end $$;
