-- identity.staff_login_otp_verify: check the 6-digit email OTP for a pending staff login.
-- Callers: rada_api.
-- Parameters: p_token_hash, p_code_hash, p_ip, p_user_agent.
-- Raises: RD400 hash_invalid.
-- Invariants: single-use on ok (row deleted); 5 wrong attempts delete the pending login (outcome locked);
-- expired/unknown returns invalid; every checked attempt writes a staff_totp login event.
create or replace function identity.staff_login_otp_verify(p_token_hash text, p_code_hash text, p_ip text,
                                                           p_user_agent text)
returns table(outcome text, user_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_row identity.staff_logins_pending;
begin
    if not identity.hash_ok(p_token_hash) or not identity.hash_ok(p_code_hash) then
        raise exception 'token and code hashes must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtext('staff_otp:' || p_token_hash));
    select * into v_row from identity.staff_logins_pending p where p.token_hash = p_token_hash for update;
    if not found then
        return query select 'invalid'::text, null::uuid;
        return;
    end if;
    if v_row.expires_at <= now() or v_row.code_hash is null then
        delete from identity.staff_logins_pending p where p.token_hash = p_token_hash;
        return query select 'invalid'::text, null::uuid;
        return;
    end if;
    if v_row.code_hash = p_code_hash then
        delete from identity.staff_logins_pending p where p.token_hash = p_token_hash;
        perform identity.login_event('staff_totp', 'ok', v_row.user_id, null, p_ip, p_user_agent);
        return query select 'ok'::text, v_row.user_id;
        return;
    end if;
    v_row.wrong := v_row.wrong + 1;
    if v_row.wrong >= 5 then
        delete from identity.staff_logins_pending p where p.token_hash = p_token_hash;
        perform identity.login_event('staff_totp', 'locked', v_row.user_id, null, p_ip, p_user_agent);
        return query select 'locked'::text, null::uuid;
        return;
    end if;
    update identity.staff_logins_pending p set wrong = v_row.wrong where p.token_hash = p_token_hash;
    perform identity.login_event('staff_totp', 'wrong', v_row.user_id, null, p_ip, p_user_agent);
    return query select 'wrong'::text, null::uuid;
end $$;
