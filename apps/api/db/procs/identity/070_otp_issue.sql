-- identity.otp_issue: record a one-time code for a phone after the per-phone and per-ip budgets, without revealing
-- whether the phone is known (both budgets are consumed before the lookup).
-- Callers: rada_api.
-- Parameters: p_phone (+254 and 9 digits), p_ip, p_code_hash (hex sha256 of the code), p_ttl (1 minute to 1 hour).
-- Raises: RD400 phone_invalid, hash_invalid, lifetime_invalid.
-- Invariants: outcomes in order locked, phone_limited, ip_limited, unknown_phone, sent; a resend replaces the code
-- but never resets the wrong-attempt counter; every outcome writes a login event.
create or replace function identity.otp_issue(p_phone text, p_ip text, p_code_hash text, p_ttl interval)
returns table(outcome text, user_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_lock timestamptz;
    v_user uuid;
    v_phone_key text;
begin
    if not identity.phone_ok(p_phone) then
        raise exception 'phone must be +254 and 9 digits' using errcode = 'RD400', hint = 'phone_invalid';
    end if;
    if not identity.hash_ok(p_code_hash) then
        raise exception 'code hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_ttl is null or p_ttl < interval '1 minute' or p_ttl > interval '1 hour' then
        raise exception 'ttl must be 1 minute to 1 hour' using errcode = 'RD400', hint = 'lifetime_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtext('otp:' || p_phone));
    select s.locked_until into v_lock from identity.otp_state s where s.phone = p_phone;
    if v_lock is not null and v_lock > now() then
        perform identity.login_event('otp_issue', 'locked', null, p_phone, p_ip, null);
        return query select 'locked'::text, null::uuid;
        return;
    end if;
    v_phone_key := 'otp_send:phone:' || encode(sha256(convert_to(p_phone, 'UTF8')), 'hex');
    if not (select r.allowed from identity.rate_limit_hit(v_phone_key, 3600, 3) r) then
        perform identity.login_event('otp_issue', 'phone_limited', null, p_phone, p_ip, null);
        return query select 'phone_limited'::text, null::uuid;
        return;
    end if;
    if not (select r.allowed from identity.rate_limit_hit('otp_send:ip:' || coalesce(p_ip, '-'), 3600, 20) r) then
        perform identity.login_event('otp_issue', 'ip_limited', null, p_phone, p_ip, null);
        return query select 'ip_limited'::text, null::uuid;
        return;
    end if;
    select u.id into v_user from identity.users u
    where u.phone = p_phone and u.status = 'active' and identity.holds_kind(u.id, array['owner_user', 'technician']);
    if v_user is null then
        perform identity.login_event('otp_issue', 'unknown_phone', null, p_phone, p_ip, null);
        return query select 'unknown_phone'::text, null::uuid;
        return;
    end if;
    insert into identity.otp_state(phone, code_hash, expires_at) values (p_phone, p_code_hash, now() + p_ttl)
    on conflict (phone) do update set code_hash = excluded.code_hash, expires_at = excluded.expires_at, updated_at = now();
    perform identity.login_event('otp_issue', 'sent', v_user, p_phone, p_ip, null);
    return query select 'sent'::text, v_user;
end $$;
