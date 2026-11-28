-- tenancy.tenant_create: create a tenant with its single owner.
-- Callers: rada_api.
-- Parameters: p_actor (staff customers_edit, or an owner user creating a tenant for itself), p_kind
-- (sacco | group | owner), p_name (1..120), p_owner (an active owner user).
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied; RD400 kind_invalid, name_invalid; RD404 user_unknown.
-- Invariants: the owner membership is created in the same transaction (memberships_one_owner holds); runs under
-- bypass because the tenant does not exist before the call; audited and announced on the outbox.
create or replace function tenancy.tenant_create(p_actor uuid, p_kind text, p_name text, p_owner uuid)
returns tenancy.tenant_t
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_id uuid;
begin
    perform identity.actor_kind(p_actor);
    if identity.staff_role_of(p_actor) is not null then
        perform identity.assert_staff(p_actor, 'customers_edit');
    elsif identity.holds_kind(p_actor, array['owner_user']) and p_owner = p_actor then
        perform set_config('app.bypass_rls', 'on', true);
        perform set_config('app.tenant_id', '', true);
    else
        raise exception 'staff customers_edit or self-service only' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    if p_kind not in ('sacco', 'group', 'owner') then
        raise exception 'kind must be sacco, group or owner' using errcode = 'RD400', hint = 'kind_invalid';
    end if;
    if p_name is null or length(btrim(p_name)) not between 1 and 120 then
        raise exception 'name must be 1..120 chars' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    if not exists (select 1 from identity.users u where u.id = p_owner and identity.holds_kind(u.id, array['owner_user']) and u.status = 'active') then
        raise exception 'owner must be an active owner user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    insert into tenancy.tenants(kind, name) values (p_kind, btrim(p_name)) returning id into v_id;
    insert into tenancy.memberships(tenant_id, user_id, role) values (v_id, p_owner, 'owner');
    perform audit.record(p_actor, v_id, 'tenancy.tenant_created',
                         jsonb_build_object('tenant_id', v_id, 'kind', p_kind, 'owner', p_owner));
    perform core.events_append('tenant:' || v_id::text, 'tenancy.tenant_created',
                               jsonb_build_object('tenant_id', v_id, 'kind', p_kind, 'owner', p_owner));
    return tenancy.tenant_row(v_id);
end $$;
