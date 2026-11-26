-- identity.pin_device_decline: staff refuse a technician's pending device, so it can never sign in.
-- Callers: rada_api.
-- Parameters: p_actor (technicians_edit), p_user, p_device_id (a device of that user).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 device_unknown;
-- RD409 device_not_pending.
-- Invariants: only a pending device is declined. It becomes locked, which only a fresh registration undoes, and the
-- user's active device and sessions are untouched. Returns true when it declined; false when the device is already
-- locked, writing nothing. An active device raises device_not_pending: approving another device is what retires
-- it. A disabled user's device can be declined, so the queue can be cleared. Decided under the user's device lock
-- (the one pin_device_register and pin_device_approve take) and the row lock. Audited once per decline.
create or replace function identity.pin_device_decline(p_actor uuid, p_user uuid, p_device_id uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_status text;
begin
    perform identity.assert_staff(p_actor, 'technicians_edit');
    perform pg_advisory_xact_lock(hashtext('devices:' || p_user::text));
    select d.status into v_status from identity.devices d where d.id = p_device_id and d.user_id = p_user for update;
    if v_status is null then
        raise exception 'device does not belong to the user' using errcode = 'RD404', hint = 'device_unknown';
    end if;
    if v_status = 'locked' then
        return false;
    end if;
    if v_status <> 'pending' then
        raise exception 'only a pending device can be declined' using errcode = 'RD409', hint = 'device_not_pending';
    end if;
    update identity.devices d set status = 'locked' where d.id = p_device_id;
    perform audit.record(p_actor, null, 'identity.device_declined',
                         jsonb_build_object('user_id', p_user, 'device_id', p_device_id));
    return true;
end $$;
