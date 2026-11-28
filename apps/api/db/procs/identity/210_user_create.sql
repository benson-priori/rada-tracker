-- identity.user_create: staff create an owner user, a technician or another staff user.
-- Callers: rada_api.
-- Parameters: p_actor (customers_edit for owner_user, technicians_edit for technician, staff_manage for staff),
-- p_kind, p_phone (+254 and 9 digits; required unless staff), p_email (lower-case; required for staff), p_name
-- (1..120), p_role (null for owner_user, in_house | contractor, super | ops | finance | support).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 kind_invalid, role_invalid,
-- phone_invalid, email_invalid, name_invalid; RD409 phone_in_use, email_in_use, super_admin_cap.
-- Invariants: the super cap is checked under the same advisory lock as staff_role_set; audited. A staff user starts
-- its 72 hours (identity.staff_trusted) now, from the column's default, and raises the security alert
-- staff_trust_reset.
create or replace function identity.user_create(p_actor uuid, p_kind text, p_phone text, p_email text, p_name text, p_role text)
returns uuid
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_perm text;
    v_id uuid;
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
       or (p_kind = 'technician' and p_role not in ('in_house', 'contractor'))
       or (p_kind = 'staff' and p_role not in ('super', 'ops', 'finance', 'support')) then
        raise exception 'role does not fit the kind' using errcode = 'RD400', hint = 'role_invalid';
    end if;
    if (p_kind <> 'staff' and p_phone is null) or (p_phone is not null and not identity.phone_ok(p_phone)) then
        raise exception 'phone must be +254 and 9 digits' using errcode = 'RD400', hint = 'phone_invalid';
    end if;
    if (p_kind = 'staff' and p_email is null) or (p_email is not null and not identity.email_ok(p_email)) then
        raise exception 'email must be lower-case and well formed' using errcode = 'RD400', hint = 'email_invalid';
    end if;
    if p_name is null or length(btrim(p_name)) not between 1 and 120 then
        raise exception 'name must be 1..120 chars' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    if p_phone is not null and exists (select 1 from identity.users u where u.phone = p_phone) then
        raise exception 'phone already registered' using errcode = 'RD409', hint = 'phone_in_use';
    end if;
    if p_email is not null and exists (select 1 from identity.users u where u.email = p_email) then
        raise exception 'email already registered' using errcode = 'RD409', hint = 'email_in_use';
    end if;
    if p_kind = 'staff' and p_role = 'super' then
        perform pg_advisory_xact_lock(hashtext('identity:super_cap'));
        if (select count(*) from identity.users u join identity.user_roles r on r.user_id = u.id and r.kind = 'staff' and r.role = 'super'
            where u.status = 'active') >= 2 then
            raise exception 'at most two super admins' using errcode = 'RD409', hint = 'super_admin_cap';
        end if;
    end if;
    insert into identity.users(kind, phone, email, name, staff_role)
    values (p_kind, p_phone, p_email, btrim(p_name), p_role)
    returning id, trusted_from into v_id, v_trusted;
    insert into identity.user_roles(user_id, kind, role) values (v_id, p_kind, p_role)
    on conflict (user_id, kind) do update set role = excluded.role;
    perform audit.record(p_actor, null, 'identity.user_created', jsonb_build_object('user_id', v_id, 'kind', p_kind, 'role', p_role));
    if p_kind = 'staff' then
        perform core.security_alert('staff_trust_reset', 'medium', v_id::text, jsonb_build_object(
            'actor', p_actor, 'user', v_id, 'what', 'created', 'trusted_from', v_trusted));
    end if;
    return v_id;
end $$;
