-- tenancy.tenant_set_status: staff suspend, close or reactivate a tenant.
-- Callers: rada_api.
-- Parameters: p_actor (customers_edit), p_tenant, p_status (active | suspended | closed).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 status_invalid;
-- RD404 tenant_not_found.
-- Invariants: members keep their rows; every tenant-scoped procedure refuses an inactive tenant; audited and
-- announced on the outbox.
create or replace function tenancy.tenant_set_status(p_actor uuid, p_tenant uuid, p_status text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_old text;
begin
    perform identity.assert_staff(p_actor, 'customers_edit');
    if p_status not in ('active', 'suspended', 'closed') then
        raise exception 'status must be active, suspended or closed' using errcode = 'RD400', hint = 'status_invalid';
    end if;
    select t.status into v_old from tenancy.tenants t where t.id = p_tenant for update;
    if not found then
        raise exception 'unknown tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    update tenancy.tenants t set status = p_status, updated_at = now() where t.id = p_tenant;
    perform audit.record(p_actor, p_tenant, 'tenancy.tenant_status_set',
                         jsonb_build_object('status', p_status, 'was', v_old));
    perform core.events_append('tenant:' || p_tenant::text, 'tenancy.tenant_status_set',
                               jsonb_build_object('tenant_id', p_tenant, 'status', p_status, 'was', v_old));
end $$;
