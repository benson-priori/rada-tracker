-- identity.email_otp_verify: check a one-time code for an email; attempts are counted per email whether or not a user
-- exists, five wrong attempts lock the email for 30 minutes, a correct code is consumed.
-- Callers: rada_api.
-- Parameters: p_email, p_code_hash, p_ip, p_user_agent.
-- Raises: RD400 email_invalid, hash_invalid.
-- Invariants: outcomes locked, unknown, expired, wrong, ok; the lock window resets the counter when it ends; the
-- same wrong code twice counts twice; every outcome writes a login event.
create or replace function identity.email_otp_verify(p_email text, p_code_hash text, p_ip text, p_user_agent text)
returns table(outcome text, user_id uuid, kind text)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_email text;
    v_state identity.email_otp_state;
    v_user identity.users;
    v_outcome text;
begin
    v_email := lower(btrim(coalesce(p_email, '')));
    if not identity.email_ok(v_email) then
        raise exception 'email must be lower-case and well formed' using errcode = 'RD400', hint = 'email_invalid';
    end if;
    if not identity.hash_ok(p_code_hash) then
        raise exception 'code hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    perform pg_advisory_xact_lock(hashtext('email_otp:' || v_email));
    insert into identity.email_otp_state(email) values (v_email) on conflict do nothing;
    select * into v_state from identity.email_otp_state s where s.email = v_email for update;
    if v_state.locked_until is not null and v_state.locked_until > now() then
        perform identity.login_event('otp_verify', 'locked', null, null, p_ip, p_user_agent);
        return query select 'locked'::text, null::uuid, null::text;
        return;
    end if;
    if v_state.locked_until is not null then
        v_state.wrong := 0;
        v_state.locked_until := null;
    end if;
    select * into v_user from identity.users u
    where u.email = v_email and u.status = 'active' and u.kind in ('owner_user', 'technician');
    if v_state.code_hash is null or v_user.id is null then
        v_outcome := 'unknown';
    elsif now() > v_state.expires_at then
        v_outcome := 'expired';
    elsif v_state.code_hash <> p_code_hash then
        v_outcome := 'wrong';
    else
        update identity.email_otp_state s set code_hash = null, expires_at = null, wrong = 0, locked_until = null, updated_at = now()
        where s.email = v_email;
        perform identity.login_event('otp_verify', 'ok', v_user.id, null, p_ip, p_user_agent);
        return query select 'ok'::text, v_user.id, v_user.kind;
        return;
    end if;
    v_state.wrong := v_state.wrong + 1;
    if v_state.wrong >= 5 then
        v_state.locked_until := now() + interval '30 minutes';
        v_outcome := 'locked';
    end if;
    update identity.email_otp_state s set wrong = v_state.wrong, locked_until = v_state.locked_until, updated_at = now()
    where s.email = v_email;
    perform identity.login_event('otp_verify', v_outcome, v_user.id, null, p_ip, p_user_agent);
    return query select v_outcome, null::uuid, null::text;
end $$;
