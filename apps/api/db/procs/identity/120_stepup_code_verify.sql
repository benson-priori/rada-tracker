-- identity.stepup_code_verify: check an SMS step-up code for a session; five wrong attempts lock it for 30 minutes.
-- Callers: rada_api (the app then calls stepup_grant on ok).
-- Parameters: p_session, p_code_hash.
-- Raises: RD400 hash_invalid.
-- Invariants: outcomes ok (consumed), wrong, expired, locked. A session that is no longer live answers expired
-- rather than raising, because a session dying between issuing a code and verifying it is routine (a revoked
-- session, the staff idle timeout, a refresh-reuse revocation) and the caller does the same thing about it:
-- sign in again and ask for a new code. The lock window resets the counter when it ends.
create or replace function identity.stepup_code_verify(p_session uuid, p_code_hash text)
returns text
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_user uuid;
    v_c identity.stepup_codes;
    v_outcome text;
begin
    if not identity.hash_ok(p_code_hash) then
        raise exception 'code hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    select s.user_id into v_user from identity.sessions s
    where s.id = p_session and s.revoked_at is null and now() <= s.absolute_expires_at;
    if v_user is null then
        return 'expired';
    end if;
    perform pg_advisory_xact_lock(hashtext('stepup:' || p_session::text));
    insert into identity.stepup_codes(session_id) values (p_session) on conflict do nothing;
    select * into v_c from identity.stepup_codes c where c.session_id = p_session for update;
    if v_c.locked_until is not null and v_c.locked_until > now() then
        return 'locked';
    end if;
    if v_c.locked_until is not null then
        v_c.wrong := 0;
        v_c.locked_until := null;
    end if;
    if v_c.code_hash is null or now() > v_c.expires_at then
        v_outcome := 'expired';
    elsif v_c.code_hash <> p_code_hash then
        v_outcome := 'wrong';
    else
        update identity.stepup_codes c set code_hash = null, expires_at = null, wrong = 0, locked_until = null, updated_at = now()
        where c.session_id = p_session;
        perform identity.login_event('stepup', 'ok', v_user, null, null, null, jsonb_build_object('session_id', p_session));
        return 'ok';
    end if;
    v_c.wrong := v_c.wrong + 1;
    if v_c.wrong >= 5 then
        v_c.locked_until := now() + interval '30 minutes';
        v_outcome := 'locked';
    end if;
    update identity.stepup_codes c set wrong = v_c.wrong, locked_until = v_c.locked_until, updated_at = now()
    where c.session_id = p_session;
    perform identity.login_event('stepup', v_outcome, v_user, null, null, null, jsonb_build_object('session_id', p_session));
    return v_outcome;
end $$;
