-- identity.pin_device_approve: staff make a technician's pending device the single active one.
-- Callers: rada_api.
-- Parameters: p_actor (technicians_edit), p_user, p_device_id (a device of that user).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 device_unknown;
-- RD409 user_disabled, device_not_pending.
-- Invariants: only a pending device of an active user is approved. Every other active or pending device of the
-- user is locked, so a stale registration left waiting can never later retire the phone approved here; the active
-- ones lose their sessions (with their step-up grants). Returns true when it approved; false when the device is
-- already the active one, writing nothing, so a repeat neither moves approved_at nor adds an audit row. A locked
-- device stays locked: it was retired by a PIN lockout, a decline or approving another device, and only a fresh
-- registration brings the person back on it. The status is read under the user's device lock (the one
-- pin_device_register takes) and the row lock, so two approvals racing for different devices cannot both win.
-- Audited once per approval, with the devices it locked.
drop function if exists identity.pin_device_approve(uuid, uuid, uuid);
create or replace function identity.pin_device_approve(p_actor uuid, p_user uuid, p_device_id uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_status text;
    v_locked uuid[];
begin
    perform identity.assert_staff(p_actor, 'technicians_edit');
    perform pg_advisory_xact_lock(hashtext('devices:' || p_user::text));
    select d.status into v_status from identity.devices d where d.id = p_device_id and d.user_id = p_user for update;
    if v_status is null then
        raise exception 'device does not belong to the user' using errcode = 'RD404', hint = 'device_unknown';
    end if;
    if v_status = 'active' then
        return false;
    end if;
    if exists (select 1 from identity.users u where u.id = p_user and u.status <> 'active') then
        raise exception 'the user is disabled' using errcode = 'RD409', hint = 'user_disabled';
    end if;
    if v_status <> 'pending' then
        raise exception 'only a pending device can be approved' using errcode = 'RD409', hint = 'device_not_pending';
    end if;
    with others as (
        update identity.devices d set status = 'locked'
        where d.user_id = p_user and d.id <> p_device_id and d.status in ('active', 'pending')
        returning d.id
    ), revoked as (
        update identity.sessions s set revoked_at = now()
        where s.revoked_at is null and s.device_id in (select id from others)
        returning s.id
    ), dropped as (
        delete from identity.stepup_grants g where g.session_id in (select id from revoked)
    )
    select coalesce(array_agg(o.id order by o.id), '{}') into v_locked from others o;
    update identity.devices d set status = 'active', approved_at = now() where d.id = p_device_id;
    perform audit.record(p_actor, null, 'identity.device_approved',
                         jsonb_build_object('user_id', p_user, 'device_id', p_device_id, 'locked', to_jsonb(v_locked)));
    return true;
end $$;
