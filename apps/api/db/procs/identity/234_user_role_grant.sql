-- identity.user_role_grant: give an existing user one more kind (staff, owner_user or technician), so one person
-- with one email can use the office, the owner app and the fundi app.
-- Callers: rada_api.
-- Parameters: p_actor (customers_edit for owner_user, technicians_edit for technician, staff_manage for staff),
-- p_user (an active user), p_kind, p_role (null for owner_user, in_house | contractor, super | ops | finance | support).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 kind_invalid, role_invalid,
-- phone_invalid (owner_user and technician need a phone), email_invalid (staff needs an email); RD404 user_unknown;
-- RD409 role_held (change a held staff role with staff_role_set), super_admin_cap.
-- Invariants: the super cap is checked under the same advisory lock as staff_role_set; audited; a newly granted
-- staff kind starts its 72 hours (identity.staff_trusted) now and raises the security alert staff_trust_reset.
create or replace function identity.user_role_grant(p_actor uuid, p_user uuid, p_kind text, p_role text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_perm text;
    v_u identity.users;
    v_trusted timestamptz;
begin
    perform identity.actor_kind(p_actor);
    if identity.staff_role_of(p_actor) is null then
        raise exception 'staff only' using errcode = 'RD403', hint = 'not_staff';
    end if;
    v_perm := case p_kind when 'owner_user' then 'customers_edit' when 'technician' then 'technicians_edit'
                          when 'staff' then 'staff_manage' end;
    if v_perm is null then
        raise exception 'kind must be owner_user, technician or staff' using errcode = 'RD400', hint = 'kind_invalid';
    end if;
    perform identity.assert_staff(p_actor, v_perm);
    if (p_kind = 'owner_user' and p_role is not null)
       or (p_kind = 'technician' and (p_role is null or p_role <> all (array['in_house', 'contractor'])))
       or (p_kind = 'staff' and (p_role is null or p_role <> all (array['super', 'ops', 'finance', 'support']))) then
        raise exception 'role does not fit the kind' using errcode = 'RD400', hint = 'role_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtext('identity:super_cap'));
    select * into v_u from identity.users u where u.id = p_user and u.status = 'active' for update;
    if v_u.id is null then
        raise exception 'unknown or inactive user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_kind <> 'staff' and v_u.phone is null then
        raise exception 'the user has no phone' using errcode = 'RD400', hint = 'phone_invalid';
    end if;
    if p_kind = 'staff' and v_u.email is null then
        raise exception 'the user has no email' using errcode = 'RD400', hint = 'email_invalid';
    end if;
    if exists (select 1 from identity.user_roles r where r.user_id = p_user and r.kind = p_kind) then
        raise exception 'the user already holds this kind' using errcode = 'RD409', hint = 'role_held';
    end if;
    if p_kind = 'staff' and p_role = 'super'
       and (select count(*) from identity.users u join identity.user_roles r on r.user_id = u.id and r.kind = 'staff' and r.role = 'super'
            where u.status = 'active') >= 2 then
        raise exception 'at most two super admins' using errcode = 'RD409', hint = 'super_admin_cap';
    end if;
    insert into identity.user_roles(user_id, kind, role) values (p_user, p_kind, p_role);
    perform audit.record(p_actor, null, 'identity.user_role_granted', jsonb_build_object('user_id', p_user, 'kind', p_kind, 'role', p_role));
    if p_kind = 'staff' then
        update identity.users u set trusted_from = now(), updated_at = now() where u.id = p_user
        returning u.trusted_from into v_trusted;
        perform core.security_alert('staff_trust_reset', 'medium', p_user::text, jsonb_build_object(
            'actor', p_actor, 'user', p_user, 'what', 'granted', 'trusted_from', v_trusted));
    end if;
end $$;
