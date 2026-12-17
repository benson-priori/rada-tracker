-- identity.email_otp_issue: record a one-time code for an email after the per-email (10 an hour) and per-ip
-- (20 an hour) budgets, without revealing whether the email is known (both budgets are consumed before the lookup).
-- Callers: rada_api.
-- Parameters: p_email (lower-case well-formed email), p_ip, p_code_hash (hex sha256 of the code), p_ttl (1m..1h).
-- Raises: RD400 email_invalid, hash_invalid, lifetime_invalid.
-- Invariants: any active user with the email gets a code, whatever kinds it holds; outcomes in order locked, email_limited, ip_limited, unknown_email, sent; a resend replaces the code
-- but never resets the wrong-attempt counter; every outcome writes a login event.
create or replace function identity.email_otp_issue(p_email text, p_ip text, p_code_hash text, p_ttl interval)
returns table(outcome text, user_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_email text;
    v_lock timestamptz;
    v_user uuid;
    v_email_key text;
begin
    v_email := lower(btrim(coalesce(p_email, '')));
    if not identity.email_ok(v_email) then
        raise exception 'email must be lower-case and well formed' using errcode = 'RD400', hint = 'email_invalid';
    end if;
    if not identity.hash_ok(p_code_hash) then
        raise exception 'code hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_ttl is null or p_ttl < interval '1 minute' or p_ttl > interval '1 hour' then
        raise exception 'ttl must be 1 minute to 1 hour' using errcode = 'RD400', hint = 'lifetime_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtext('email_otp:' || v_email));
    select s.locked_until into v_lock from identity.email_otp_state s where s.email = v_email;
    if v_lock is not null and v_lock > now() then
        perform identity.login_event('otp_issue', 'locked', null, null, p_ip, null);
        return query select 'locked'::text, null::uuid;
        return;
    end if;
    v_email_key := 'otp_send:email:' || encode(sha256(convert_to(v_email, 'UTF8')), 'hex');
    if not (select r.allowed from identity.rate_limit_hit(v_email_key, 3600, 10) r) then
        perform identity.login_event('otp_issue', 'email_limited', null, null, p_ip, null);
        return query select 'email_limited'::text, null::uuid;
        return;
    end if;
    if not (select r.allowed from identity.rate_limit_hit('otp_send:ip:' || coalesce(p_ip, '-'), 3600, 20) r) then
        perform identity.login_event('otp_issue', 'ip_limited', null, null, p_ip, null);
        return query select 'ip_limited'::text, null::uuid;
        return;
    end if;
    select u.id into v_user from identity.users u
    where u.email = v_email and u.status = 'active';
    if v_user is null then
        perform identity.login_event('otp_issue', 'unknown_email', null, null, p_ip, null);
        return query select 'unknown_email'::text, null::uuid;
        return;
    end if;
    insert into identity.email_otp_state(email, code_hash, expires_at) values (v_email, p_code_hash, now() + p_ttl)
    on conflict (email) do update set code_hash = excluded.code_hash, expires_at = excluded.expires_at, updated_at = now();
    perform identity.login_event('otp_issue', 'sent', v_user, null, p_ip, null);
    return query select 'sent'::text, v_user;
end $$;
