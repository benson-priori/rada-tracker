-- tenancy.members_list: the active members of a tenant, owner first.
-- Callers: rada_api.
-- Parameters: p_actor (fleet_view, support grant included), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: RLS on memberships is active inside the call.
create or replace function tenancy.members_list(p_actor uuid, p_tenant uuid)
returns setof tenancy.member_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    return query
        select m.tenant_id, m.user_id, m.role, m.vehicle_scope, u.name, u.phone, m.created_at
        from tenancy.memberships m
        join identity.users u on u.id = m.user_id
        where m.tenant_id = p_tenant and m.status = 'active'
        order by case m.role when 'owner' then 0 when 'manager' then 1 when 'viewer' then 2 else 3 end, m.created_at;
end $$;
