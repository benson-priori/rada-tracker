-- identity.session_create: open a session for an authenticated user; the app has already verified the credential.
-- Callers: rada_api.
-- Parameters: p_user, p_kind (web | mobile | staff; staff only for staff users, the others only for owner users
-- and technicians), p_token_hash, p_refresh_hash, p_access_expires_at, p_idle_seconds (60..7776000),
-- p_absolute_expires_at, p_device_id (an active device of the user, required for mobile, ignored otherwise),
-- p_trusted, p_ip, p_user_agent.
-- Raises: RD400 kind_invalid, hash_invalid, lifetime_invalid; RD404 user_unknown, device_unknown.
-- Invariants: new_device is true when the user had no session in the last 90 days with the same device (mobile)
-- or user agent (web, staff); a retry with the same token hash returns the existing session instead of failing;
-- every creation writes a login event.
create or replace function identity.session_create(p_user uuid, p_kind text, p_token_hash text, p_refresh_hash text,
                                                   p_access_expires_at timestamptz, p_idle_seconds integer,
                                                   p_absolute_expires_at timestamptz, p_device_id uuid,
                                                   p_trusted boolean, p_ip text, p_user_agent text)
returns table(session_id uuid, new_device boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_user identity.users;
    v_device uuid;
    v_new boolean;
    v_id uuid;
begin
    if p_kind not in ('web', 'mobile', 'staff') then
        raise exception 'kind must be web, mobile or staff' using errcode = 'RD400', hint = 'kind_invalid';
    end if;
    if not identity.hash_ok(p_token_hash) or not identity.hash_ok(p_refresh_hash) then
        raise exception 'hashes must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_idle_seconds is null or p_idle_seconds not between 60 and 7776000
       or p_access_expires_at is null or p_access_expires_at <= now()
       or p_absolute_expires_at is null or p_absolute_expires_at <= now() then
        raise exception 'idle 60..7776000 s and expiries in the future' using errcode = 'RD400', hint = 'lifetime_invalid';
    end if;
    select * into v_user from identity.users u where u.id = p_user and u.status = 'active';
    if v_user.id is null then
        raise exception 'unknown or inactive user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_kind = 'staff' and not identity.holds_kind(p_user, array['staff'])
       or p_kind <> 'staff' and not identity.holds_kind(p_user, array['owner_user', 'technician']) then
        raise exception 'session kind does not fit the roles the user holds' using errcode = 'RD400', hint = 'kind_invalid';
    end if;
    if p_kind = 'mobile' then
        select d.id into v_device from identity.devices d
        where d.id = p_device_id and d.user_id = p_user and d.status = 'active';
        if v_device is null then
            raise exception 'device is not registered to the user' using errcode = 'RD404', hint = 'device_unknown';
        end if;
    end if;
    select s.id into v_id from identity.sessions s where s.token_hash = p_token_hash and s.user_id = p_user;
    if v_id is not null then
        return query select v_id, false;
        return;
    end if;
    select not exists (
        select 1 from identity.sessions s
        where s.user_id = p_user and s.created_at >= now() - interval '90 days'
          and case when p_kind = 'mobile' then s.device_id = v_device else s.user_agent = p_user_agent end
    ) into v_new;
    insert into identity.sessions(user_id, kind, token_hash, refresh_hash, access_expires_at, idle_seconds,
                                  absolute_expires_at, device_id, trusted, ip, user_agent)
    values (p_user, p_kind, p_token_hash, p_refresh_hash, p_access_expires_at, p_idle_seconds, p_absolute_expires_at,
            v_device, coalesce(p_trusted, false), left(p_ip, 64), left(p_user_agent, 512))
    returning id into v_id;
    perform identity.login_event('session_create', 'ok', p_user, v_user.phone, p_ip, p_user_agent,
                                 jsonb_build_object('kind', p_kind, 'new_device', v_new, 'session_id', v_id));
    return query select v_id, v_new;
end $$;
