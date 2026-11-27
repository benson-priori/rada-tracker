-- identity.user_set_status: staff enable or disable a user; disabling revokes everything the user holds.
-- Callers: rada_api.
-- Parameters: p_actor (staff_manage for a staff user, technicians_edit for a technician, customers_edit for an
-- owner user), p_user, p_status (active | disabled).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 status_invalid; RD404 user_unknown;
-- RD409 self_disable, last_super, super_admin_cap.
-- Invariants: a disabled user loses every session, grant and pending login in the same transaction; audited. A
-- staff user set active from disabled restarts its 72 hours (identity.users_trust_reset) and raises the security
-- alert staff_trust_reset. At least one active super admin always remains and at most two exist: both are checked
-- under the advisory lock staff_role_set and user_create take, before the row lock, so two supers disabling each
-- other at once cannot leave none.
create or replace function identity.user_set_status(p_actor uuid, p_user uuid, p_status text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_kind text;
    v_role text;
    v_was text;
    v_trusted timestamptz;
begin
    perform identity.actor_kind(p_actor);
    if identity.staff_role_of(p_actor) is null then
        raise exception 'staff only' using errcode = 'RD403', hint = 'not_staff';
    end if;
    if p_status not in ('active', 'disabled') then
        raise exception 'status must be active or disabled' using errcode = 'RD400', hint = 'status_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtext('identity:super_cap'));
    select case when identity.holds_kind(u.id, array['staff']) then 'staff' else u.kind end,
           (select r.role from identity.user_roles r where r.user_id = u.id and r.kind = 'staff'), u.status
    into v_kind, v_role, v_was from identity.users u where u.id = p_user for update;
    if v_kind is null then
        raise exception 'unknown user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    perform identity.assert_staff(p_actor, case v_kind when 'staff' then 'staff_manage' when 'technician' then 'technicians_edit'
                                                       else 'customers_edit' end);
    if p_user = p_actor and p_status = 'disabled' then
        raise exception 'cannot disable yourself' using errcode = 'RD409', hint = 'self_disable';
    end if;
    if v_kind = 'staff' and v_role = 'super' and v_was = 'active' and p_status = 'disabled'
       and not exists (select 1 from identity.users u join identity.user_roles r on r.user_id = u.id and r.kind = 'staff' and r.role = 'super'
            where u.status = 'active'
                       and u.id <> p_user) then
        raise exception 'the last active super admin' using errcode = 'RD409', hint = 'last_super';
    end if;
    if v_kind = 'staff' and v_role = 'super' and v_was <> 'active' and p_status = 'active'
       and (select count(*) from identity.users u join identity.user_roles r on r.user_id = u.id and r.kind = 'staff' and r.role = 'super'
            where u.status = 'active'
            and u.id <> p_user) >= 2 then
        raise exception 'at most two super admins' using errcode = 'RD409', hint = 'super_admin_cap';
    end if;
    update identity.users u set status = p_status, updated_at = now() where u.id = p_user
    returning u.trusted_from into v_trusted;
    if p_status = 'disabled' then
        perform identity.revoke_sessions_of(p_user);
    end if;
    perform audit.record(p_actor, null, 'identity.user_status_set', jsonb_build_object('user_id', p_user, 'status', p_status));
    if v_kind = 'staff' and p_status = 'active' and v_was <> 'active' then
        perform core.security_alert('staff_trust_reset', 'medium', p_user::text, jsonb_build_object(
            'actor', p_actor, 'user', p_user, 'what', 'activated', 'trusted_from', v_trusted));
    end if;
end $$;
