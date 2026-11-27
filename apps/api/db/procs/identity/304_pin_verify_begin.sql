-- identity.pin_verify_begin: start one PIN try on a phone that proves itself with its secret, counting the try as
-- wrong before the API checks the hash, so parallel guesses can never pass the limit; identity.pin_verify_end
-- records the result.
-- Callers: rada_api (without an access token).
-- Parameters: p_device_id, p_secret_hash (sha256 of the device secret), p_max_wrong (tries before a lock, 1..10),
-- p_lock (how long a lock lasts, 1 minute to 1 day), p_ip, p_user_agent.
-- Raises: RD400 hash_invalid, limit_invalid.
-- Invariants: outcomes invalid_device (no active user's phone with that secret, or anything else wrong with it),
-- phone_pending and phone_locked (told only to the holder of the phone's own secret), no_pin, locked (with its
-- end), check (with the user, the hash and the lock end this try sets if it is wrong). A lock that has passed
-- clears the count on the next try. Every outcome but check writes a login event.
create or replace function identity.pin_verify_begin(p_device_id uuid, p_secret_hash text, p_max_wrong integer,
                                                     p_lock interval, p_ip text, p_user_agent text)
returns table(outcome text, user_id uuid, pin_hash text, locked_until timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_device identity.devices;
    v_pin identity.pins;
begin
    if not identity.hash_ok(p_secret_hash) then
        raise exception 'secret hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_max_wrong is null or p_max_wrong not between 1 and 10
       or p_lock is null or p_lock < interval '1 minute' or p_lock > interval '1 day' then
        raise exception 'tries 1..10 and lock 1 minute to 1 day' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    select d.* into v_device from identity.devices d join identity.users u on u.id = d.user_id
    where d.id = p_device_id and d.secret_hash = p_secret_hash and u.status = 'active'
      and identity.holds_kind(u.id, array['owner_user', 'technician']);
    if v_device.id is null then
        perform identity.login_event('pin_verify', 'invalid_device', null, null, p_ip, p_user_agent);
        return query select 'invalid_device'::text, null::uuid, null::text, null::timestamptz;
        return;
    end if;
    if v_device.status <> 'active' then
        perform identity.login_event('pin_verify', 'phone_' || v_device.status, v_device.user_id, null, p_ip,
                                     p_user_agent);
        return query select 'phone_' || v_device.status, v_device.user_id, null::text, null::timestamptz;
        return;
    end if;
    select p.* into v_pin from identity.pins p where p.user_id = v_device.user_id for update;
    if v_pin.user_id is null then
        perform identity.login_event('pin_verify', 'no_pin', v_device.user_id, null, p_ip, p_user_agent);
        return query select 'no_pin'::text, v_device.user_id, null::text, null::timestamptz;
        return;
    end if;
    if v_pin.locked_until > now() then
        perform identity.login_event('pin_verify', 'locked', v_device.user_id, null, p_ip, p_user_agent);
        return query select 'locked'::text, v_device.user_id, null::text, v_pin.locked_until;
        return;
    end if;
    if v_pin.locked_until is not null then
        v_pin.wrong := 0;
        v_pin.locked_until := null;
    end if;
    v_pin.wrong := v_pin.wrong + 1;
    if v_pin.wrong >= p_max_wrong then
        v_pin.locked_until := now() + p_lock;
    end if;
    update identity.pins p set wrong = v_pin.wrong, locked_until = v_pin.locked_until where p.user_id = v_pin.user_id;
    return query select 'check'::text, v_pin.user_id, v_pin.pin_hash, v_pin.locked_until;
end $$;
