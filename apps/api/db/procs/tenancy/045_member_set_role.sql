-- tenancy.member_set_role: change a member's role or vehicle scope (never the owner's).
-- Callers: rada_api.
-- Parameters: p_actor (team_manage), p_tenant, p_user, p_role (manager | viewer | member), p_vehicle_scope
-- (plates, normalised to upper case; null means every vehicle).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 role_invalid, vehicle_scope_empty; RD404 member_not_found; RD409 owner_immutable.
-- Invariants: the owner changes only through an ownership transfer; audited. A scope with no plate in it is
-- refused, never stored as null, because null means every vehicle and an owner who unticked every plate meant the
-- opposite.
create or replace function tenancy.member_set_role(p_actor uuid, p_tenant uuid, p_user uuid, p_role text,
                                                   p_vehicle_scope text[])
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_old text;
    v_scope text[];
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'team_manage');
    if p_role not in ('manager', 'viewer', 'member') then
        raise exception 'role must be manager, viewer or member' using errcode = 'RD400', hint = 'role_invalid';
    end if;
    if p_vehicle_scope is not null
       and not exists (select 1 from unnest(p_vehicle_scope) as s(plate) where btrim(s.plate) <> '') then
        raise exception 'a vehicle scope names at least one plate; null means every vehicle'
            using errcode = 'RD400', hint = 'vehicle_scope_empty';
    end if;
    select m.role into v_old from tenancy.memberships m
    where m.tenant_id = p_tenant and m.user_id = p_user and m.status = 'active' for update;
    if not found then
        raise exception 'no active membership' using errcode = 'RD404', hint = 'member_not_found';
    end if;
    if v_old = 'owner' then
        raise exception 'the owner changes only by transfer' using errcode = 'RD409', hint = 'owner_immutable';
    end if;
    select array_agg(distinct upper(btrim(s.plate))) into v_scope
    from unnest(p_vehicle_scope) as s(plate) where btrim(s.plate) <> '';
    update tenancy.memberships m set role = p_role, vehicle_scope = v_scope, updated_at = now()
    where m.tenant_id = p_tenant and m.user_id = p_user;
    perform audit.record(p_actor, p_tenant, 'tenancy.member_role_set',
                         jsonb_build_object('user_id', p_user, 'role', p_role, 'was', v_old,
                                            'vehicle_scope', to_jsonb(v_scope)));
end $$;
