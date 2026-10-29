-- billing.assert_billing_reader: require an actor who may read a tenant's billing, and set the RLS context for the
-- calling procedure.
-- Callers: procedures only (account_get, invoices_list, billing.visible_invoice).
-- Parameters: p_actor, p_tenant.
-- Raises: RD403 from identity.assert_staff or tenancy.assert_member (actor_unknown, actor_disabled, not_a_member,
-- tenant_inactive, permission_denied).
-- Invariants: the one rule for billing reads. Staff holding customers_view get the bypass context, so the caller
-- filters by p_tenant itself; anyone else must be a member holding billing_manage, and gets the tenant's context.
-- No feature gate: an owner sees what they owe whatever their package, paused included (spec 8).
create or replace function billing.assert_billing_reader(p_actor uuid, p_tenant uuid)
returns void
language plpgsql volatile
set search_path = pg_catalog
as $$
begin
    if identity.staff_has(p_actor, 'customers_view') then
        perform identity.assert_staff(p_actor, 'customers_view');
    else
        perform tenancy.assert_member(p_actor, p_tenant, 'billing_manage');
    end if;
end $$;
