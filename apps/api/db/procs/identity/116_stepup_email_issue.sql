-- identity.stepup_email_issue: store an email step-up code for any live session (owner_user, technician or staff)
-- and return the user's email address to send it to.
-- Callers: rada_api.
-- Parameters: p_session, p_code_hash, p_ttl (1 minute to 1 hour).
-- Raises: RD404 session_unknown, RD400 hash_invalid, lifetime_invalid, email_missing.
-- Invariants: three issues per hour per session (outcome limited); a reissue replaces the code and keeps the
-- wrong-attempt counter.
create or replace function identity.stepup_email_issue(p_session uuid, p_code_hash text, p_ttl interval)
returns table(outcome text, email text)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_email text;
begin
    if not identity.hash_ok(p_code_hash) then
        raise exception 'code hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_ttl is null or p_ttl < interval '1 minute' or p_ttl > interval '1 hour' then
        raise exception 'ttl must be 1 minute to 1 hour' using errcode = 'RD400', hint = 'lifetime_invalid';
    end if;
    select u.email into v_email
    from identity.sessions s join identity.users u on u.id = s.user_id
    where s.id = p_session and s.revoked_at is null and now() <= s.absolute_expires_at and u.status = 'active';
    if not found then
        raise exception 'session is not live' using errcode = 'RD404', hint = 'session_unknown';
    end if;
    if v_email is null or not identity.email_ok(v_email) then
        raise exception 'user has no email address' using errcode = 'RD400', hint = 'email_missing';
    end if;
    if not (select r.allowed from identity.rate_limit_hit('stepup_send:' || p_session::text, 3600, 3) r) then
        return query select 'limited'::text, null::text;
        return;
    end if;
    insert into identity.stepup_codes(session_id, code_hash, expires_at) values (p_session, p_code_hash, now() + p_ttl)
    on conflict (session_id) do update set code_hash = excluded.code_hash, expires_at = excluded.expires_at, updated_at = now();
    return query select 'sent'::text, v_email;
end $$;
