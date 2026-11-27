-- identity.phone_auto_approve_set: staff let one technician's new phones become active on registration, without
-- waiting for approval, until p_until (a store review account).
-- Callers: rada_api (staff with technicians_edit).
-- Parameters: p_actor (staff), p_user (the technician), p_until (in the future).
-- Raises: RD403 from identity.assert_staff; RD400 until_invalid; RD404 technician_unknown; RD409 user_disabled.
-- Invariants: one switch per technician, replaced on repeat; audited identity.phone_auto_approve_set.
create or replace function identity.phone_auto_approve_set(p_actor uuid, p_user uuid, p_until timestamptz)
returns table(user_id uuid, until timestamptz, set_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
#variable_conflict use_column
declare
    v_status text;
begin
    perform identity.assert_staff(p_actor, 'technicians_edit');
    if p_until is null or p_until <= now() then
        raise exception 'the date must be in the future' using errcode = 'RD400', hint = 'until_invalid';
    end if;
    select u.status into v_status from identity.users u where u.id = p_user and identity.holds_kind(u.id, array['technician']) for update;
    if not found then
        raise exception 'no such technician' using errcode = 'RD404', hint = 'technician_unknown';
    end if;
    if v_status <> 'active' then
        raise exception 'the user is disabled' using errcode = 'RD409', hint = 'user_disabled';
    end if;
    insert into identity.phone_auto_approvals as a(user_id, until, set_by, set_at)
    values (p_user, p_until, p_actor, now())
    on conflict (user_id) do update set until = excluded.until, set_by = excluded.set_by, set_at = excluded.set_at;
    perform audit.record(p_actor, null, 'identity.phone_auto_approve_set',
                         jsonb_build_object('user_id', p_user, 'until', p_until));
    return query select a.user_id, a.until, a.set_at from identity.phone_auto_approvals a where a.user_id = p_user;
end $$;
