-- tenancy.ownership_transfers_list: the transfers of a tenant, newest first.
-- Callers: rada_api.
-- Parameters: p_actor (member with ownership_transfer, or staff customers_view), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, not_staff.
-- Invariants: read-only.
create or replace function tenancy.ownership_transfers_list(p_actor uuid, p_tenant uuid)
returns setof tenancy.transfer_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
begin
    if identity.actor_kind(p_actor) = 'staff' then
        perform identity.assert_staff(p_actor, 'customers_view');
    else
        perform tenancy.assert_member(p_actor, p_tenant, 'ownership_transfer');
    end if;
    return query
        select (tenancy.transfer_row(x.id)).* from tenancy.ownership_transfers x
        where x.tenant_id = p_tenant order by x.started_at desc;
end $$;
