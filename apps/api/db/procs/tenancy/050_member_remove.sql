-- tenancy.member_remove: remove a member from a tenant; a user with no membership left is signed out everywhere.
-- Callers: rada_api.
-- Parameters: p_actor (team_manage), p_tenant, p_user.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD409 owner_immutable.
-- Invariants: false when there is no active membership (a retry); the owner cannot be removed; audited.
create or replace function tenancy.member_remove(p_actor uuid, p_tenant uuid, p_user uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_role text;
    v_sessions integer := 0;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'team_manage');
    select m.role into v_role from tenancy.memberships m
    where m.tenant_id = p_tenant and m.user_id = p_user and m.status = 'active' for update;
    if not found then
        return false;
    end if;
    if v_role = 'owner' then
        raise exception 'the owner cannot be removed' using errcode = 'RD409', hint = 'owner_immutable';
    end if;
    update tenancy.memberships m set status = 'removed', updated_at = now()
    where m.tenant_id = p_tenant and m.user_id = p_user;
    perform set_config('app.bypass_rls', 'on', true);
    if not exists (select 1 from tenancy.memberships m where m.user_id = p_user and m.status = 'active') then
        v_sessions := identity.revoke_sessions_of(p_user);
    end if;
    perform set_config('app.bypass_rls', 'off', true);
    perform audit.record(p_actor, p_tenant, 'tenancy.member_removed',
                         jsonb_build_object('user_id', p_user, 'was', v_role, 'sessions_revoked', v_sessions));
    return true;
end $$;
