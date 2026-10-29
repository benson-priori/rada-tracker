-- identity.pin_device_approve: staff make a technician's pending device the single active one.
-- Callers: rada_api.
-- Parameters: p_actor (technicians_edit), p_user, p_device_id (a device of that user).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 device_unknown.
-- Invariants: every other active device of the user is locked and its sessions revoked (with their step-up
-- grants); idempotent, so approving twice leaves the same single active device; audited.
create or replace function identity.pin_device_approve(p_actor uuid, p_user uuid, p_device_id uuid)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    perform identity.assert_staff(p_actor, 'technicians_edit');
    perform pg_advisory_xact_lock(hashtext('devices:' || p_user::text));
    if not exists (select 1 from identity.devices d where d.id = p_device_id and d.user_id = p_user) then
        raise exception 'device does not belong to the user' using errcode = 'RD404', hint = 'device_unknown';
    end if;
    with others as (
        update identity.devices d set status = 'locked'
        where d.user_id = p_user and d.id <> p_device_id and d.status = 'active'
        returning d.id
    ), revoked as (
        update identity.sessions s set revoked_at = now()
        where s.revoked_at is null and s.device_id in (select id from others)
        returning s.id
    )
    delete from identity.stepup_grants g where g.session_id in (select id from revoked);
    update identity.devices d set status = 'active', approved_at = now() where d.id = p_device_id;
    perform audit.record(p_actor, null, 'identity.device_approved',
                         jsonb_build_object('user_id', p_user, 'device_id', p_device_id));
end $$;
