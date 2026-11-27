-- tenancy.invite_accept: an owner user joins a tenant with the invite sent to their phone.
-- Callers: rada_api.
-- Parameters: p_actor (an owner user), p_token_hash.
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied (not an owner user), invite_phone_mismatch,
-- tenant_inactive; RD400 hash_invalid; RD404 invite_not_found (unknown, expired, revoked or used).
-- Invariants: runs under bypass because the actor is not a member yet; an existing active membership is kept and
-- the invite marked accepted (idempotent); audited and announced on the outbox.
create or replace function tenancy.invite_accept(p_actor uuid, p_token_hash text)
returns tenancy.membership_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_phone text;
    v_inv tenancy.invites;
    v_m tenancy.memberships;
begin
    if not (identity.actor_kind(p_actor) is not null and identity.holds_kind(p_actor, array['owner_user'])) then
        raise exception 'only owner users accept invites' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    if not identity.hash_ok(p_token_hash) then
        raise exception 'token hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select * into v_inv from tenancy.invites i
    where i.token_hash = p_token_hash and i.accepted_at is null and i.revoked_at is null and i.expires_at > now()
    for update;
    if v_inv.id is null then
        raise exception 'no open invite for this token' using errcode = 'RD404', hint = 'invite_not_found';
    end if;
    select u.phone into v_phone from identity.users u where u.id = p_actor;
    if v_phone is distinct from v_inv.phone then
        raise exception 'invite was sent to another phone' using errcode = 'RD403', hint = 'invite_phone_mismatch';
    end if;
    if not exists (select 1 from tenancy.tenants t where t.id = v_inv.tenant_id and t.status = 'active') then
        raise exception 'tenant is not active' using errcode = 'RD403', hint = 'tenant_inactive';
    end if;
    select * into v_m from tenancy.memberships m
    where m.tenant_id = v_inv.tenant_id and m.user_id = p_actor for update;
    if v_m.user_id is null then
        insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope)
        values (v_inv.tenant_id, p_actor, v_inv.role, v_inv.vehicle_scope) returning * into v_m;
    elsif v_m.status <> 'active' then
        update tenancy.memberships m
        set role = v_inv.role, vehicle_scope = v_inv.vehicle_scope, status = 'active', updated_at = now()
        where m.tenant_id = v_inv.tenant_id and m.user_id = p_actor returning * into v_m;
    end if;
    update tenancy.invites i set accepted_at = now(), accepted_by = p_actor where i.id = v_inv.id;
    perform audit.record(p_actor, v_inv.tenant_id, 'tenancy.invite_accepted',
                         jsonb_build_object('invite_id', v_inv.id, 'role', v_m.role));
    perform core.events_append('tenant:' || v_inv.tenant_id::text, 'tenancy.member_joined',
                               jsonb_build_object('tenant_id', v_inv.tenant_id, 'user_id', p_actor, 'role', v_m.role));
    return (v_m.tenant_id, v_m.role, v_m.vehicle_scope)::tenancy.membership_t;
end $$;
