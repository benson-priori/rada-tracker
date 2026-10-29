-- tenancy.invite_create: invite a phone number into a tenant with a role; the user row is created when missing so
-- the OTP path can reach the number.
-- Callers: rada_api (sends the invite link).
-- Parameters: p_actor (team_manage), p_tenant, p_phone (+254 and 9 digits), p_role (manager | viewer | member),
-- p_vehicle_scope (plates, normalised to upper case; null means every vehicle), p_token_hash.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 role_invalid, phone_invalid, hash_invalid, vehicle_scope_empty; RD409 already_member, phone_in_use (the phone belongs to a
-- staff or technician user).
-- Invariants: one open invite per tenant and phone (an earlier one is revoked), 72 hours; never returns the hash;
-- audited. A scope with no plate in it is refused, never stored as null, because null means every vehicle and an
-- owner who unticked every plate meant the opposite.
create or replace function tenancy.invite_create(p_actor uuid, p_tenant uuid, p_phone text, p_role text,
                                                 p_vehicle_scope text[], p_token_hash text)
returns tenancy.invite_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_user identity.users;
    v_scope text[];
    v_inv tenancy.invites;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'team_manage');
    if p_role not in ('manager', 'viewer', 'member') then
        raise exception 'role must be manager, viewer or member' using errcode = 'RD400', hint = 'role_invalid';
    end if;
    if not identity.phone_ok(p_phone) then
        raise exception 'phone must be +254 and 9 digits' using errcode = 'RD400', hint = 'phone_invalid';
    end if;
    if not identity.hash_ok(p_token_hash) then
        raise exception 'token hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_vehicle_scope is not null
       and not exists (select 1 from unnest(p_vehicle_scope) as s(plate) where btrim(s.plate) <> '') then
        raise exception 'a vehicle scope names at least one plate; null means every vehicle'
            using errcode = 'RD400', hint = 'vehicle_scope_empty';
    end if;
    select * into v_user from identity.users u where u.phone = p_phone;
    if v_user.id is not null and v_user.kind <> 'owner_user' then
        raise exception 'phone belongs to a non-customer user' using errcode = 'RD409', hint = 'phone_in_use';
    end if;
    if v_user.id is not null and exists (select 1 from tenancy.memberships m
                                         where m.tenant_id = p_tenant and m.user_id = v_user.id
                                           and m.status = 'active') then
        raise exception 'already a member' using errcode = 'RD409', hint = 'already_member';
    end if;
    if v_user.id is null then
        insert into identity.users(kind, phone) values ('owner_user', p_phone) returning * into v_user;
    end if;
    select array_agg(distinct upper(btrim(s.plate))) into v_scope
    from unnest(p_vehicle_scope) as s(plate) where btrim(s.plate) <> '';
    update tenancy.invites i set revoked_at = now()
    where i.tenant_id = p_tenant and i.phone = p_phone and i.accepted_at is null and i.revoked_at is null;
    insert into tenancy.invites(tenant_id, phone, role, vehicle_scope, token_hash, invited_by, expires_at)
    values (p_tenant, p_phone, p_role, v_scope, p_token_hash, p_actor, now() + interval '72 hours')
    returning * into v_inv;
    perform audit.record(p_actor, p_tenant, 'tenancy.invite_created',
                         jsonb_build_object('invite_id', v_inv.id, 'user_id', v_user.id, 'role', p_role,
                                            'phone_last3', right(p_phone, 3)));
    return (v_inv.id, v_inv.tenant_id, v_inv.phone, v_inv.role, v_inv.vehicle_scope, v_inv.invited_by,
            v_inv.expires_at, v_inv.created_at)::tenancy.invite_t;
end $$;
