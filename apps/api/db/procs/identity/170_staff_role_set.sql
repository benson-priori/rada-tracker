-- identity.staff_role_set: change a staff user's role; at most two super admins exist.
-- Callers: rada_api.
-- Parameters: p_actor (staff_manage), p_user (a staff user), p_role (super | ops | finance | support).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 role_invalid; RD404 user_unknown;
-- RD409 super_admin_cap.
-- Invariants: the super cap is checked under an advisory lock so two concurrent promotions cannot both pass;
-- audited. A change in either direction restarts the user's 72 hours (identity.users_trust_reset) and raises the
-- security alert staff_trust_reset with the role and what it was; the same role again does neither.
create or replace function identity.staff_role_set(p_actor uuid, p_user uuid, p_role text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_old text;
    v_trusted timestamptz;
begin
    perform identity.assert_staff(p_actor, 'staff_manage');
    if p_role not in ('super', 'ops', 'finance', 'support') then
        raise exception 'role must be super, ops, finance or support' using errcode = 'RD400', hint = 'role_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtext('identity:super_cap'));
    select u.staff_role into v_old from identity.users u where u.id = p_user and u.kind = 'staff' for update;
    if not found then
        raise exception 'unknown staff user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_role = 'super' and v_old <> 'super'
       and (select count(*) from identity.users u where u.kind = 'staff' and u.staff_role = 'super' and u.status = 'active'
            and u.id <> p_user) >= 2 then
        raise exception 'at most two super admins' using errcode = 'RD409', hint = 'super_admin_cap';
    end if;
    update identity.users u set staff_role = p_role, updated_at = now() where u.id = p_user
    returning u.trusted_from into v_trusted;
    perform audit.record(p_actor, null, 'identity.staff_role_set', jsonb_build_object('user_id', p_user, 'role', p_role, 'was', v_old));
    if p_role is distinct from v_old then
        perform core.security_alert('staff_trust_reset', 'medium', p_user::text, jsonb_build_object(
            'actor', p_actor, 'user', p_user, 'what', 'role', 'role', p_role, 'was', v_old,
            'trusted_from', v_trusted));
    end if;
end $$;
