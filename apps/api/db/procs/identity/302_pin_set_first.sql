-- identity.pin_set_first: store a user's first PIN hash from their own mobile session; a user who already has one
-- changes it only through identity.pin_reset, which needs an SMS code.
-- Callers: rada_api.
-- Parameters: p_actor (the session's user), p_session (a live mobile session of the actor on an active device),
-- p_pin_hash (argon2id, made by the API after its easy-PIN check).
-- Raises: RD400 hash_invalid; RD403 not_mobile_session.
-- Invariants: true when stored, false when a PIN already existed (nothing changed); audited when stored.
create or replace function identity.pin_set_first(p_actor uuid, p_session uuid, p_pin_hash text)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_device uuid;
    v_n integer;
begin
    if p_pin_hash is null or p_pin_hash !~ '^\$argon2id\$' or length(p_pin_hash) > 200 then
        raise exception 'pin hash must be argon2id' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    select s.device_id into v_device
    from identity.sessions s join identity.devices d on d.id = s.device_id
    where s.id = p_session and s.user_id = p_actor and s.kind = 'mobile' and s.revoked_at is null
      and s.absolute_expires_at > now() and d.user_id = p_actor and d.status = 'active';
    if v_device is null then
        raise exception 'not a mobile session' using errcode = 'RD403', hint = 'not_mobile_session';
    end if;
    insert into identity.pins(user_id, pin_hash) values (p_actor, p_pin_hash) on conflict (user_id) do nothing;
    get diagnostics v_n = row_count;
    if v_n > 0 then
        perform audit.record(p_actor, null, 'identity.pin_set', jsonb_build_object('device_id', v_device));
    end if;
    return v_n > 0;
end $$;
