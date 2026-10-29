-- tenancy.tenant_get: one tenant for one of its members (support grant included) or for staff.
-- Callers: rada_api.
-- Parameters: p_actor, p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied (members);
-- RD403 not_staff, permission_denied and RD404 tenant_not_found (staff customers_view).
-- Invariants: read-only.
create or replace function tenancy.tenant_get(p_actor uuid, p_tenant uuid)
returns tenancy.tenant_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_row tenancy.tenant_t;
begin
    if identity.actor_kind(p_actor) = 'staff' and identity.staff_has(p_actor, 'customers_view') then
        perform identity.assert_staff(p_actor, 'customers_view');
    else
        perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    end if;
    v_row := tenancy.tenant_row(p_tenant);
    if v_row.id is null then
        raise exception 'unknown tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    return v_row;
end $$;
