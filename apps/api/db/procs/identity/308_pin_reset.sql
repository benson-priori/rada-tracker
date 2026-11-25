-- identity.pin_reset: set a user's new PIN after the API has spent their SMS code and admitted their phone; clears
-- the PIN lock and signs out everything else: every live session of the user is revoked (this phone's older ones
-- too, it gets a fresh session next) and the push tokens of the user's other phones are deleted.
-- Callers: rada_api (without an access token, after identity.otp_verify answered ok for the user).
-- Parameters: p_user, p_device_id and p_secret_hash (the user's own active phone), p_pin_hash (argon2id), p_ip,
-- p_user_agent.
-- Raises: RD400 hash_invalid; RD404 device_unknown (not that user's active phone with that secret).
-- Invariants: one PIN per user; returns the number of revoked sessions that were not on this phone (other phones
-- and the web); audited and logged as a login event.
create or replace function identity.pin_reset(p_user uuid, p_device_id uuid, p_secret_hash text, p_pin_hash text,
                                              p_ip text, p_user_agent text)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_others integer;
    v_tokens integer;
begin
    if p_pin_hash is null or p_pin_hash !~ '^\$argon2id\$' or length(p_pin_hash) > 200
       or not identity.hash_ok(p_secret_hash) then
        raise exception 'pin hash must be argon2id' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    perform 1 from identity.devices d
    where d.id = p_device_id and d.user_id = p_user and d.secret_hash = p_secret_hash and d.status = 'active'
    for update;
    if not found then
        raise exception 'not the user''s active phone' using errcode = 'RD404', hint = 'device_unknown';
    end if;
    insert into identity.pins(user_id, pin_hash) values (p_user, p_pin_hash)
    on conflict (user_id) do update set pin_hash = excluded.pin_hash, wrong = 0, locked_until = null, set_at = now();
    select count(*) filter (where s.device_id is distinct from p_device_id) into v_others
    from identity.sessions s
    where s.user_id = p_user and s.revoked_at is null and s.absolute_expires_at > now();
    perform identity.revoke_sessions_of(p_user, null);
    with gone as (
        delete from identity.push_tokens t
        where t.device_id in (select d.id from identity.devices d where d.user_id = p_user and d.id <> p_device_id)
        returning 1
    )
    select count(*) into v_tokens from gone;
    perform identity.login_event('pin_reset', 'ok', p_user, null, p_ip, p_user_agent,
                                 jsonb_build_object('device_id', p_device_id, 'others', v_others));
    perform audit.record(p_user, null, 'identity.pin_reset',
                         jsonb_build_object('device_id', p_device_id, 'sessions_ended', v_others,
                                            'push_tokens_removed', v_tokens));
    return v_others;
end $$;
