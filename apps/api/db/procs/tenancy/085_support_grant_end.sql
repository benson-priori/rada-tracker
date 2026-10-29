-- tenancy.support_grant_end: the owner withdraws support access at once.
-- Callers: rada_api.
-- Parameters: p_actor (support_grant), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: false when there was no active grant (a retry); audited.
create or replace function tenancy.support_grant_end(p_actor uuid, p_tenant uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_id uuid;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'support_grant');
    update tenancy.support_grants g set ended_at = now()
    where g.tenant_id = p_tenant and g.ended_at is null
    returning g.id into v_id;
    if v_id is null then
        return false;
    end if;
    perform audit.record(p_actor, p_tenant, 'tenancy.support_grant_ended', jsonb_build_object('grant_id', v_id));
    return true;
end $$;
