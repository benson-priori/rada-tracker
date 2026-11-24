-- identity.pin_verify_end: record the result of the PIN try identity.pin_verify_begin started.
-- Callers: rada_api.
-- Parameters: p_user, p_ok, p_device_id, p_ip, p_user_agent.
-- Raises: RD404 user_unknown (no PIN for that user).
-- Invariants: a right PIN clears the count and any lock its own try set; a wrong one keeps the count begin made, and
-- the try that reaches the limit raises one pin_locked security alert. Returns the active lock end or null.
create or replace function identity.pin_verify_end(p_user uuid, p_ok boolean, p_device_id uuid, p_ip text,
                                                   p_user_agent text)
returns timestamptz
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_locked timestamptz;
    v_wrong integer;
begin
    select p.locked_until, p.wrong into v_locked, v_wrong from identity.pins p where p.user_id = p_user for update;
    if not found then
        raise exception 'no pin for that user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_ok then
        update identity.pins p set wrong = 0, locked_until = null where p.user_id = p_user;
        perform identity.login_event('pin_verify', 'ok', p_user, null, p_ip, p_user_agent,
                                     jsonb_build_object('device_id', p_device_id));
        return null;
    end if;
    if v_locked > now() then
        perform identity.login_event('pin_verify', 'locked', p_user, null, p_ip, p_user_agent,
                                     jsonb_build_object('device_id', p_device_id, 'wrong', v_wrong));
        perform core.security_alert('pin_locked', 'medium', p_user::text,
                                    jsonb_build_object('device_id', p_device_id, 'ip', p_ip));
        return v_locked;
    end if;
    perform identity.login_event('pin_verify', 'wrong', p_user, null, p_ip, p_user_agent,
                                 jsonb_build_object('device_id', p_device_id, 'wrong', v_wrong));
    return null;
end $$;
