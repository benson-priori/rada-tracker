-- identity.session_refresh: rotate a refresh token with reuse detection and mobile device binding.
-- Callers: rada_api.
-- Parameters: p_refresh_hash (presented), p_new_token_hash, p_new_refresh_hash, p_access_expires_at,
-- p_device_secret_hash (mobile sessions, else null), p_ip, p_user_agent.
-- Raises: RD400 hash_invalid, lifetime_invalid.
-- Invariants: outcomes reused (the hash is a session's previous refresh hash: that session is revoked, audited
-- and alerted), invalid, device_mismatch, rotated (the old refresh hash is kept as previous_refresh_hash so a
-- replay is detected); every outcome writes a login event.
create or replace function identity.session_refresh(p_refresh_hash text, p_new_token_hash text, p_new_refresh_hash text,
                                                    p_access_expires_at timestamptz, p_device_secret_hash text,
                                                    p_ip text, p_user_agent text)
returns table(outcome text, session_id uuid, user_id uuid, kind text)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_s identity.sessions;
    v_user_status text;
    v_device identity.devices;
begin
    if not identity.hash_ok(p_refresh_hash) or not identity.hash_ok(p_new_token_hash) or not identity.hash_ok(p_new_refresh_hash)
       or (p_device_secret_hash is not null and not identity.hash_ok(p_device_secret_hash)) then
        raise exception 'hashes must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_access_expires_at is null or p_access_expires_at <= now() then
        raise exception 'access expiry must be in the future' using errcode = 'RD400', hint = 'lifetime_invalid';
    end if;
    select * into v_s from identity.sessions s where s.previous_refresh_hash = p_refresh_hash for update;
    if v_s.id is not null then
        update identity.sessions s set revoked_at = coalesce(s.revoked_at, now()) where s.id = v_s.id;
        delete from identity.stepup_grants g where g.session_id = v_s.id;
        perform audit.record(v_s.user_id, null, 'identity.refresh_reuse', jsonb_build_object('session_id', v_s.id, 'ip', p_ip));
        perform core.security_alert('refresh_reuse', 'high', v_s.user_id::text,
                                    jsonb_build_object('session_id', v_s.id, 'kind', v_s.kind, 'ip', p_ip));
        perform identity.login_event('refresh', 'reused', v_s.user_id, null, p_ip, p_user_agent,
                                     jsonb_build_object('session_id', v_s.id));
        return query select 'reused'::text, v_s.id, v_s.user_id, v_s.kind;
        return;
    end if;
    select * into v_s from identity.sessions s where s.refresh_hash = p_refresh_hash for update;
    select u.status into v_user_status from identity.users u where u.id = v_s.user_id;
    if v_s.id is null or v_s.revoked_at is not null or now() > v_s.absolute_expires_at
       or v_user_status is distinct from 'active' then
        perform identity.login_event('refresh', 'invalid', v_s.user_id, null, p_ip, p_user_agent);
        return query select 'invalid'::text, null::uuid, null::uuid, null::text;
        return;
    end if;
    if v_s.kind = 'mobile' then
        select * into v_device from identity.devices d where d.id = v_s.device_id;
        if v_device.id is null or v_device.status <> 'active' or p_device_secret_hash is null
           or v_device.secret_hash <> p_device_secret_hash then
            perform identity.login_event('refresh', 'device_mismatch', v_s.user_id, null, p_ip, p_user_agent,
                                         jsonb_build_object('session_id', v_s.id, 'device_id', v_s.device_id));
            return query select 'device_mismatch'::text, v_s.id, v_s.user_id, v_s.kind;
            return;
        end if;
    end if;
    update identity.sessions s
    set previous_refresh_hash = s.refresh_hash, refresh_hash = p_new_refresh_hash, token_hash = p_new_token_hash,
        access_expires_at = p_access_expires_at, last_seen = now()
    where s.id = v_s.id;
    perform identity.login_event('refresh', 'rotated', v_s.user_id, null, p_ip, p_user_agent,
                                 jsonb_build_object('session_id', v_s.id));
    return query select 'rotated'::text, v_s.id, v_s.user_id, v_s.kind;
end $$;
