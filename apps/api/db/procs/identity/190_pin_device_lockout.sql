-- identity.pin_device_lockout: after five wrong PINs the app locks the device; it proves itself with its secret.
-- Callers: rada_api (possibly without a valid access token).
-- Parameters: p_device_id, p_secret_hash.
-- Raises: nothing.
-- Invariants: 0 when the device or hash does not match (no information leaks); otherwise the device is locked,
-- every session bound to it revoked, an audit row with actor null and a security alert written; returns the
-- number of sessions revoked (0 on a retry).
create or replace function identity.pin_device_lockout(p_device_id uuid, p_secret_hash text)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_user uuid;
    v_n integer;
begin
    select d.user_id into v_user from identity.devices d
    where d.id = p_device_id and d.secret_hash = p_secret_hash for update;
    if v_user is null then
        return 0;
    end if;
    update identity.devices d set status = 'locked' where d.id = p_device_id;
    with r as (
        update identity.sessions s set revoked_at = now()
        where s.device_id = p_device_id and s.revoked_at is null
        returning s.id
    ), g as (
        delete from identity.stepup_grants where session_id in (select id from r)
    )
    select count(*) into v_n from r;
    perform audit.record(null, null, 'identity.device_lockout',
                         jsonb_build_object('device_id', p_device_id, 'user_id', v_user, 'count', v_n));
    perform core.security_alert('pin_lockout', 'medium', v_user::text, jsonb_build_object('device_id', p_device_id));
    return v_n;
end $$;
