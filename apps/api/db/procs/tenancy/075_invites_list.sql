-- tenancy.invites_list: the open invites of a tenant, newest first, never the token hash.
-- Callers: rada_api.
-- Parameters: p_actor (team_manage), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: expired invites are not listed.
create or replace function tenancy.invites_list(p_actor uuid, p_tenant uuid)
returns setof tenancy.invite_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'team_manage');
    return query
        select i.id, i.tenant_id, i.phone, i.role, i.vehicle_scope, i.invited_by, i.expires_at, i.created_at
        from tenancy.invites i
        where i.tenant_id = p_tenant and i.accepted_at is null and i.revoked_at is null and i.expires_at > now()
        order by i.created_at desc;
end $$;
