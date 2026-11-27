-- tenancy.assert_member: require an active membership of the actor in the tenant holding a permission, and set the
-- tenant RLS context for the calling procedure. A staff actor holding fleet_view_granted passes for the
-- support_grant permissions while the tenant has an active support grant (role support_grant, no scope). A staff
-- actor whose staff role is super passes for every owner_user permission in any active tenant with no grant at all
-- (role super_admin, no scope), and marks the transaction app.actor_role = super_admin so audit.record stamps
-- by = super_admin on every row it writes under that power. Super power is read before any membership, so it never
-- narrows to a membership the same person happens to hold in that tenant.
-- Callers: procedures only (every tenant-scoped procedure calls it first).
-- Parameters: p_actor, p_tenant, p_perm (identity.permission_matrix.perm for kind owner_user or support_grant).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: sets app.tenant_id = p_tenant and app.bypass_rls = off for the rest of the transaction before
-- reading memberships and grants, so the reads themselves go through the policy; every procedure establishes its
-- own context at entry, and app.actor_role is cleared there unless this call grants super power. A super admin
-- passes for any permission the matrix lists for kind owner_user under any role; every other actor needs the
-- permission under its own role. Every path that does not read the tenant through a membership reads its status
-- on its own and refuses a tenant that does not exist, so no status can be null here.
-- Returns (tenant_id, role, vehicle_scope).
create or replace function tenancy.assert_member(p_actor uuid, p_tenant uuid, p_perm text)
returns tenancy.membership_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_matrix_kind text := 'owner_user';
    v_role text;
    v_scope text[];
    v_tenant_status text;
    v_super boolean := false;
begin
    perform identity.actor_kind(p_actor);
    if p_tenant is null then
        raise exception 'tenant required' using errcode = 'RD403', hint = 'not_a_member';
    end if;
    perform set_config('app.bypass_rls', 'off', true);
    perform set_config('app.tenant_id', p_tenant::text, true);
    perform set_config('app.actor_role', '', true);
    if identity.staff_role_of(p_actor) = 'super' then
        v_super := true;
        v_role := 'super_admin';
        v_scope := null;
        perform set_config('app.actor_role', 'super_admin', true);
        select t.status into v_tenant_status from tenancy.tenants t where t.id = p_tenant;
        if not found then
            raise exception 'not a member of this tenant' using errcode = 'RD403', hint = 'not_a_member';
        end if;
    else
        select m.role, m.vehicle_scope, t.status into v_role, v_scope, v_tenant_status
        from tenancy.memberships m
        join tenancy.tenants t on t.id = m.tenant_id
        where m.tenant_id = p_tenant and m.user_id = p_actor and m.status = 'active';
        if not found then
            if exists (select 1 from identity.permission_matrix pm
                       where pm.kind = 'staff' and pm.role = identity.staff_role_of(p_actor)
                         and pm.perm = 'fleet_view_granted')
               and exists (select 1 from tenancy.support_grants g
                           where g.tenant_id = p_tenant and g.ended_at is null and g.until > now()) then
                v_matrix_kind := 'support_grant';
                v_role := 'support_grant';
                v_scope := null;
                select t.status into v_tenant_status from tenancy.tenants t where t.id = p_tenant;
                if not found then
                    raise exception 'not a member of this tenant' using errcode = 'RD403', hint = 'not_a_member';
                end if;
            else
                raise exception 'not a member of this tenant' using errcode = 'RD403', hint = 'not_a_member';
            end if;
        end if;
    end if;
    if v_tenant_status <> 'active' then
        raise exception 'tenant is not active' using errcode = 'RD403', hint = 'tenant_inactive';
    end if;
    if not exists (select 1 from identity.permission_matrix pm
                   where pm.kind = v_matrix_kind and pm.perm = p_perm
                     and (v_super or pm.role = v_role)) then
        raise exception 'permission % denied', p_perm using errcode = 'RD403', hint = 'permission_denied';
    end if;
    return (p_tenant, v_role, v_scope)::tenancy.membership_t;
end $$;
