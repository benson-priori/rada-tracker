-- identity.push_token_set: store the Expo push token of the mobile device the session is bound to.
-- Callers: rada_api.
-- Parameters: p_actor (the session's user), p_session (a live mobile session of the actor on an active device),
-- p_token (Expo's token grammar).
-- Raises: RD400 token_invalid; RD403 not_mobile_session.
-- Invariants: one token per device; a token another device holds moves to this one; a disabled token set again is
-- live again; audited only when something changed, so the app may send it on every start.
create or replace function identity.push_token_set(p_actor uuid, p_session uuid, p_token text)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_device uuid;
    v_moved uuid;
begin
    if p_token is null or p_token !~ '^Expo(nent)?PushToken\[[A-Za-z0-9_-]{1,64}\]$' then
        raise exception 'push token invalid' using errcode = 'RD400', hint = 'token_invalid';
    end if;
    select s.device_id into v_device
    from identity.sessions s join identity.devices d on d.id = s.device_id
    where s.id = p_session and s.user_id = p_actor and s.kind = 'mobile' and s.revoked_at is null
      and s.absolute_expires_at > now() and d.user_id = p_actor and d.status = 'active';
    if v_device is null then
        raise exception 'not a mobile session' using errcode = 'RD403', hint = 'not_mobile_session';
    end if;
    perform pg_advisory_xact_lock(hashtext('push_token:' || p_token));
    if exists (select 1 from identity.push_tokens t
               where t.device_id = v_device and t.token = p_token and t.disabled_at is null) then
        return;
    end if;
    delete from identity.push_tokens t where t.token = p_token and t.device_id <> v_device
    returning t.device_id into v_moved;
    insert into identity.push_tokens(device_id, token) values (v_device, p_token)
    on conflict (device_id) do update
        set token = excluded.token, set_at = now(), disabled_at = null, disabled_reason = null;
    perform audit.record(p_actor, null, 'identity.push_token_set',
                         jsonb_build_object('device_id', v_device, 'moved_from', v_moved));
end $$;
