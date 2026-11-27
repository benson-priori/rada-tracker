-- identity.assert_staff: require a Rada staff actor whose role holds a permission, and lift tenant RLS for the
-- calling procedure (staff work across tenants; every such read or write is audited by the caller).
-- Callers: procedures only.
-- Parameters: p_actor, p_perm (identity.permission_matrix.perm for kind staff).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied.
-- Invariants: staff is the staff kind in identity.user_roles, whatever the legacy users.kind says; sets app.bypass_rls = on and app.tenant_id = '' for the rest of the transaction (set_config local);
-- every procedure establishes its own context at entry and never relies on what a previous call left.
-- Returns the staff role.
create or replace function identity.assert_staff(p_actor uuid, p_perm text)
returns text
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_role text;
begin
    perform identity.actor_kind(p_actor);
    v_role := identity.staff_role_of(p_actor);
    if v_role is null then
        raise exception 'staff only' using errcode = 'RD403', hint = 'not_staff';
    end if;
    if not exists (select 1 from identity.permission_matrix where kind = 'staff' and role = v_role and perm = p_perm) then
        raise exception 'permission % denied', p_perm using errcode = 'RD403', hint = 'permission_denied';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    return v_role;
end $$;
