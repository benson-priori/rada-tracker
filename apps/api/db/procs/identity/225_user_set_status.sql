-- identity.user_set_status: staff enable or disable a user; disabling revokes everything the user holds.
-- Callers: rada_api.
-- Parameters: p_actor (staff_manage for a staff user, technicians_edit for a technician, customers_edit for an
-- owner user), p_user, p_status (active | disabled).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 status_invalid; RD404 user_unknown;
-- RD409 self_disable.
-- Invariants: a disabled user loses every session, grant and pending login in the same transaction; audited. A
-- staff user set active from disabled restarts its 72 hours (identity.users_trust_reset) and raises the security
-- alert staff_trust_reset.
create or replace function identity.user_set_status(p_actor uuid, p_user uuid, p_status text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_kind text;
    v_was text;
    v_trusted timestamptz;
begin
    if identity.actor_kind(p_actor) <> 'staff' then
        raise exception 'staff only' using errcode = 'RD403', hint = 'not_staff';
    end if;
    if p_status not in ('active', 'disabled') then
        raise exception 'status must be active or disabled' using errcode = 'RD400', hint = 'status_invalid';
    end if;
    select u.kind, u.status into v_kind, v_was from identity.users u where u.id = p_user for update;
    if v_kind is null then
        raise exception 'unknown user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    perform identity.assert_staff(p_actor, case v_kind when 'staff' then 'staff_manage' when 'technician' then 'technicians_edit'
                                                       else 'customers_edit' end);
    if p_user = p_actor and p_status = 'disabled' then
        raise exception 'cannot disable yourself' using errcode = 'RD409', hint = 'self_disable';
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
