-- identity.staff_login_otp_create: a pending staff login carrying a hashed 6-digit email OTP.
-- Callers: rada_api.
-- Parameters: p_user (active staff), p_token_hash, p_code_hash, p_expires_at (within one hour).
-- Raises: RD400 hash_invalid, lifetime_invalid; RD404 user_unknown.
-- Invariants: expired pending logins of the user are deleted first; wrong attempt counter starts at 0.
create or replace function identity.staff_login_otp_create(p_user uuid, p_token_hash text, p_code_hash text,
                                                           p_expires_at timestamptz)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    if not identity.hash_ok(p_token_hash) or not identity.hash_ok(p_code_hash) then
        raise exception 'token and code hashes must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_expires_at is null or p_expires_at <= now() or p_expires_at > now() + interval '1 hour' then
        raise exception 'expiry must be within the next hour' using errcode = 'RD400', hint = 'lifetime_invalid';
    end if;
    if not exists (select 1 from identity.users u where u.id = p_user and identity.holds_kind(u.id, array['staff']) and u.status = 'active') then
        raise exception 'unknown staff user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    delete from identity.staff_logins_pending p where p.user_id = p_user and p.expires_at <= now();
    insert into identity.staff_logins_pending(token_hash, user_id, code_hash, wrong, expires_at)
    values (p_token_hash, p_user, p_code_hash, 0, p_expires_at)
    on conflict (token_hash) do update
        set user_id = excluded.user_id,
            code_hash = excluded.code_hash,
            wrong = 0,
            expires_at = excluded.expires_at;
end $$;
