-- tenancy.invite_revoke: withdraw an open invite.
-- Callers: rada_api.
-- Parameters: p_actor (team_manage), p_tenant, p_invite.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: false when the invite is not open in this tenant (a retry); audited.
create or replace function tenancy.invite_revoke(p_actor uuid, p_tenant uuid, p_invite uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_id uuid;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'team_manage');
    update tenancy.invites i set revoked_at = now()
    where i.id = p_invite and i.tenant_id = p_tenant and i.accepted_at is null and i.revoked_at is null
    returning i.id into v_id;
    if v_id is null then
        return false;
    end if;
    perform audit.record(p_actor, p_tenant, 'tenancy.invite_revoked', jsonb_build_object('invite_id', p_invite));
    return true;
end $$;
