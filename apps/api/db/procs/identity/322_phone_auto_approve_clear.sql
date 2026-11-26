-- identity.phone_auto_approve_clear: staff switch off a technician's phone auto-approval, so new phones wait for
-- approval again.
-- Callers: rada_api (staff with technicians_edit).
-- Parameters: p_actor (staff), p_user (the technician).
-- Raises: RD403 from identity.assert_staff.
-- Invariants: true when a switch was removed, audited identity.phone_auto_approve_cleared; false when there was none,
-- writing nothing.
create or replace function identity.phone_auto_approve_clear(p_actor uuid, p_user uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    perform identity.assert_staff(p_actor, 'technicians_edit');
    delete from identity.phone_auto_approvals a where a.user_id = p_user;
    if not found then
        return false;
    end if;
    perform audit.record(p_actor, null, 'identity.phone_auto_approve_cleared', jsonb_build_object('user_id', p_user));
    return true;
end $$;
