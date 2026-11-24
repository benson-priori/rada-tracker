-- payments.unmatched_access: refuse anyone who may not see the money that has not found a trip (internal).
-- Callers: payments.unmatched_list and payments.unmatched_count, before they read a payment.
-- Parameters: p_actor, p_tenant (null means every tenant, which needs staff customer_billing_edit).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, not_staff,
-- feature_off (the tenant path only).
-- Invariants: with a tenant, a member with payments_assign and no vehicle_scope passes while the tenant's package has
-- payments; a member limited to some vehicles is permission_denied, because reconciling money nobody has placed is the
-- owner's and the unscoped manager's work (user decision 2026-10-23), and the refusal speaks only of their own
-- membership. Without a tenant, staff reach every unmatched payment including those with no tenant at all, which is
-- where a wrong shortcode lands and where somebody has to look; that path is never gated by a package.
create or replace function payments.unmatched_access(p_actor uuid, p_tenant uuid)
returns void
language plpgsql volatile
set search_path = pg_catalog
as $$
begin
    if p_tenant is null then
        perform identity.assert_staff(p_actor, 'customer_billing_edit');
    elsif (tenancy.assert_member(p_actor, p_tenant, 'payments_assign')).vehicle_scope is not null then
        raise exception 'a member limited to some vehicles cannot handle unmatched money'
            using errcode = 'RD403', hint = 'permission_denied';
    else
        perform billing.require_feature(p_tenant, 'payments');
    end if;
end $$;
