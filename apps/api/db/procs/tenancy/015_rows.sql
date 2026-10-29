-- tenancy.tenant_row, tenancy.transfer_row: project a tenant (with its current owner) or a transfer onto the
-- published composite types. Called after the caller established its RLS context.
-- Callers: procedures only.
-- Parameters: the id.
-- Raises: nothing (null composite when the row is not visible).
-- Invariants: read-only.
create or replace function tenancy.tenant_row(p_tenant uuid)
returns tenancy.tenant_t
language sql stable
security definer set search_path = pg_catalog, tenancy
as $$
    select (t.id, t.kind, t.name, t.status,
            (select m.user_id from tenancy.memberships m where m.tenant_id = t.id and m.role = 'owner' and m.status = 'active'),
            t.created_at)::tenancy.tenant_t
    from tenancy.tenants t where t.id = p_tenant
$$;

create or replace function tenancy.transfer_row(p_transfer uuid)
returns tenancy.transfer_t
language sql stable
security definer set search_path = pg_catalog, tenancy
as $$
    select (x.id, x.tenant_id, x.from_user, x.to_user, x.status, x.started_at, x.accepted_at, x.confirmed_by,
            x.confirmed_at, x.completed_at, x.expires_at)::tenancy.transfer_t
    from tenancy.ownership_transfers x where x.id = p_transfer
$$;
