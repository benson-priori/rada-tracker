-- identity.stepup_code_issue: store an SMS step-up code for a web session and return the phone to send it to.
-- Callers: rada_api.
-- Parameters: p_session, p_code_hash, p_ttl (1 minute to 1 hour).
-- Raises: RD404 session_unknown, RD400 hash_invalid, lifetime_invalid.
-- Invariants: three issues per hour per session (outcome limited); a reissue replaces the code and keeps the
-- wrong-attempt counter.
create or replace function identity.stepup_code_issue(p_session uuid, p_code_hash text, p_ttl interval)
returns table(outcome text, phone text)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_phone text;
begin
    if not identity.hash_ok(p_code_hash) then
        raise exception 'code hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_ttl is null or p_ttl < interval '1 minute' or p_ttl > interval '1 hour' then
        raise exception 'ttl must be 1 minute to 1 hour' using errcode = 'RD400', hint = 'lifetime_invalid';
    end if;
    select u.phone into v_phone
    from identity.sessions s join identity.users u on u.id = s.user_id
    where s.id = p_session and s.revoked_at is null and now() <= s.absolute_expires_at and u.status = 'active';
    if not found then
        raise exception 'session is not live' using errcode = 'RD404', hint = 'session_unknown';
    end if;
    if not (select r.allowed from identity.rate_limit_hit('stepup_send:' || p_session::text, 3600, 3) r) then
        return query select 'limited'::text, null::text;
        return;
    end if;
    insert into identity.stepup_codes(session_id, code_hash, expires_at) values (p_session, p_code_hash, now() + p_ttl)
    on conflict (session_id) do update set code_hash = excluded.code_hash, expires_at = excluded.expires_at, updated_at = now();
    return query select 'sent'::text, v_phone;
end $$;
