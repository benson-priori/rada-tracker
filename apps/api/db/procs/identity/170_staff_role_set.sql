-- identity.staff_role_set: change a staff user's role; at most two super admins exist.
-- Callers: rada_api.
-- Parameters: p_actor (staff_manage), p_user (a staff user), p_role (super | ops | finance | support).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 role_invalid; RD404 user_unknown;
-- RD409 super_admin_cap, last_super.
-- Invariants: the super cap and the last active super are checked under an advisory lock, before the row lock, so
-- two concurrent promotions cannot both pass and two supers demoting each other cannot leave none. The actor's
-- permission is read under the same lock, so an actor demoted by a concurrent call is refused; audited. A
-- change in either direction restarts the user's 72 hours (identity.users_trust_reset) and raises the security
-- alert staff_trust_reset with the role and what it was; the same role again does neither.
create or replace function identity.staff_role_set(p_actor uuid, p_user uuid, p_role text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_old text;
    v_status text;
    v_trusted timestamptz;
begin
    perform pg_advisory_xact_lock(hashtext('identity:super_cap'));
    perform identity.assert_staff(p_actor, 'staff_manage');
    if p_role not in ('super', 'ops', 'finance', 'support') then
        raise exception 'role must be super, ops, finance or support' using errcode = 'RD400', hint = 'role_invalid';
    end if;
    select r.role, u.status into v_old, v_status from identity.users u
    join identity.user_roles r on r.user_id = u.id and r.kind = 'staff' where u.id = p_user for update of u;
    if not found then
        raise exception 'unknown staff user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_role = 'super' and v_old <> 'super'
       and (select count(*) from identity.users u join identity.user_roles r on r.user_id = u.id and r.kind = 'staff' and r.role = 'super'
            where u.status = 'active'
            and u.id <> p_user) >= 2 then
        raise exception 'at most two super admins' using errcode = 'RD409', hint = 'super_admin_cap';
    end if;
    if v_old = 'super' and p_role <> 'super' and v_status = 'active'
       and not exists (select 1 from identity.users u join identity.user_roles r on r.user_id = u.id and r.kind = 'staff' and r.role = 'super'
            where u.status = 'active'
                       and u.id <> p_user) then
        raise exception 'the last active super admin' using errcode = 'RD409', hint = 'last_super';
    end if;
    update identity.user_roles r set role = p_role where r.user_id = p_user and r.kind = 'staff';
    update identity.users u set staff_role = case when u.kind = 'staff' then p_role else u.staff_role end, updated_at = now()
    where u.id = p_user
    returning u.trusted_from into v_trusted;
    perform audit.record(p_actor, null, 'identity.staff_role_set', jsonb_build_object('user_id', p_user, 'role', p_role, 'was', v_old));
    if p_role is distinct from v_old then
        perform core.security_alert('staff_trust_reset', 'medium', p_user::text, jsonb_build_object(
            'actor', p_actor, 'user', p_user, 'what', 'role', 'role', p_role, 'was', v_old,
            'trusted_from', v_trusted));
    end if;
end $$;
