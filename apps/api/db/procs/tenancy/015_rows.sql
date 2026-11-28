-- tenancy.tenant_row, tenancy.transfer_row: project a tenant (with its current owner) or a transfer onto the
-- published composite types. Called after the caller established its RLS context.
-- Callers: procedures only.
-- Parameters: the id.
-- Raises: nothing (null composite when the row is not visible).
-- Invariants: read-only. owner_user_id, owner_name and owner_phone are null when the tenant has no active owner
-- membership (a tenant inserted directly, never through tenant_create); the tenant still yields its row. The phone is
-- never masked here; the API hides it from a viewer who may not see it.
create or replace function tenancy.tenant_row(p_tenant uuid)
returns tenancy.tenant_t
language sql stable
security definer set search_path = pg_catalog, tenancy
as $$
    select (t.id, t.kind, t.name, t.status,
            o.user_id, t.created_at, ou.name, ou.phone)::tenancy.tenant_t
    from tenancy.tenants t
    left join tenancy.memberships o on o.tenant_id = t.id and o.role = 'owner' and o.status = 'active'
    left join identity.users ou on ou.id = o.user_id
    where t.id = p_tenant
$$;

-- transfer_row also carries the display fields: whether an open transfer has passed its expiry, the tenant name,
-- and both parties' names and phones (never masked here; the API hides a phone the viewer may not see).
create or replace function tenancy.transfer_row(p_transfer uuid)
returns tenancy.transfer_t
language sql stable
security definer set search_path = pg_catalog, tenancy
as $$
    select (x.id, x.tenant_id, x.from_user, x.to_user, x.status, x.started_at, x.accepted_at, x.confirmed_by,
            x.confirmed_at, x.completed_at, x.expires_at,
            x.status in ('started', 'accepted', 'confirmed') and x.expires_at <= now(),
            t.name, fu.name, fu.phone, tu.name, tu.phone)::tenancy.transfer_t
    from tenancy.ownership_transfers x
    join tenancy.tenants t on t.id = x.tenant_id
    join identity.users fu on fu.id = x.from_user
    join identity.users tu on tu.id = x.to_user
    where x.id = p_transfer
$$;
